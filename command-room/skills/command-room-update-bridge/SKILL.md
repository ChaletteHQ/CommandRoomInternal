---
name: command-room-update-bridge
surfaces: cowork
slack_fallback: "Updates apply from a chat with your Command Room folder attached — run the update there; Slack picks up the new version automatically."
description: "Applies product updates to this workspace. Fires on: 'what's new in command room', 'whats new', 'update command room', 'check for updates', 'install the latest', 'show my Claude instructions', 'my Claude instructions', 'show me my Claude instructions', 'show workspace instructions', 'show my workspace instructions' (the block to paste into the account's Claude instructions), 'set up what's new', 'walk my connectors', 'confirm my settings' (the one-time setup an existing workspace missed), 'finish update' (the Hub's Finish update link: this update, then the Hub's rebuild). Release notes and pending workspace-file migrations, additively, archive-never-delete. Idempotent; announces changes in plain English. Touches no scheduled chat. Does NOT fire on 'restart onboarding' (command-room-onboarding)."
---

# Command Room Update Bridge — v3.13.0+ (Option B canonical-edit-surface migrations added)

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## What this skill does

This skill is the **update ritual**: it brings a workspace current after the plugin updates — release notes, workspace-file migrations, release-manifest remediations and the runtime cache. **It touches no scheduled chat** (cr1#970, the owner's ruling 2026-11-09): scheduled chats belong to `enable-command-room-schedules` and `cockpit-setup`, and Phase 4.7 says at most one line naming them. The bridge itself touches no scheduled chat; on `finish update` the chat hands on to `rebuild my hub`, which the owner approved on cr1#1389. **It installs no dashboards.** The pinned sidebar dashboards are retired on every seat (Night M3, RETIRE1 — ruling R-M3-4): Phase 4 says the one dashboards sentence, and nothing in this skill installs, lists, refreshes or verifies a sidebar artifact. It serves two user populations with one flow:

1. **Fresh post-onboarding users.** Onboarding installs nothing into a sidebar — the Workspace Map is `list active projects`, in chat. This skill brings a new workspace current like any other.
2. **Upgrade users.** Their `command-room-onboarding` checkpoint is `status: "complete"` from a prior version, so the existing-workspace guard at Phase 0a stops onboarding from re-running. This skill surfaces what changed in the version diff and applies what is pending. Users coming from older versions may still have dashboards pinned — those are no longer refreshed, and Phase 4 adds one sentence saying they can unpin them.

Similarly, **workspace-level migrations** (e.g., the v2.7.9 prompt-restructuring Preferences entry in CLAUDE.md) won't apply automatically — those edits live in the user's workspace folder, not in the plugin source, so a plugin update on its own can't reach them.

This skill is the bridge for those. It:

1. **Detects which workspace-level migrations are pending** (CLAUDE.md preference additions, BUSINESS_CONTEXT additions, etc.) via marker checks against the user's actual workspace files
2. **Surfaces what's new** in plain language ("here's what's pending")
3. **Applies workspace migrations** with a single user confirmation (calibration question per migration where applicable)
4. **Says the one dashboards sentence** (Phase 4) — nothing is installed
5. **Logs a `plugin_update` event** so this skill is idempotent on re-runs

It is **conservative by design.** It does not modify existing data, does not run schema migrations (no schema changed in v2.7.9), and does not force install or force apply. The user always sees the list of what will change before committing, and workspace-migration items that need calibration always ask the calibration question rather than guessing. The automatic, non-confirmation exceptions are the substrate-corruption self-heal (Phase 4.4) and the dual-project-key repair (Phase 4.4b, SPEC DUALKEY1) — both are purely protective (quarantine, never delete), idempotent, and surface a friendly note only when they actually repaired something.

**Skill behavioral updates** (e.g., the entity-aware intel-intake in v2.7.9) are NOT handled by this skill — those apply automatically when the plugin SKILL.md files update through Anthropic's standard plugin distribution. This skill only handles the gaps that distribution can't bridge: workspace-folder file edits.

---

## Critical Behavioral Rules

1. **Show before do.** Never auto-apply a migration that needs a yes. Always list what's pending first, get one confirmation, then apply.
2. **Don't deprecate user choice.** If the user has Command Atlas, Commitment Cockpit, or Pay Attention To pinned (artifacts retired in v2.7.9 / v3.11.0 from the defaults), do NOT auto-uninstall them. They're harmless. Optionally surface them with the one unpin sentence (`level_up_lines.UNPIN_NOTE`, Phase 4) and nothing else — never invite a phrase: nothing in Command Room answers "unpin".
3. **Idempotent.** Re-running this skill after a successful update detects the prior `plugin_update` event and either says "you're up to date" or surfaces the next pending update. Migrations the user explicitly declined are NOT re-prompted on subsequent runs (a `workspace_migration_skipped` event prevents the loop — enforced mechanically by the `shared/scripts/migration_adjudication.py` gate in Phase 1 detection, keyed on the migration id, never on marker phrases or log prose; FB-5).
4. **Single confirmation for the migration batch, calibration questions for migrations.** The pending-migration list goes through one parent confirmation. Migrations that need calibration (Yes/Sometimes/No questions) ask their own question after the parent confirmation — not a duplicate "are you sure?" prompt, but the actual calibration content.
5. **Dashboards: one sentence, nothing installed (Night M3, RETIRE1 — ruling R-M3-4).** Phase 4 says `level_up_lines.DASHBOARDS_IN_CHAT` on every seat; this skill installs, lists, refreshes and verifies no sidebar artifact, whatever tools the session can see. Workspace migrations keep applying.
6. **Surgical edits only on workspace files.** Phase 4.5 migrations append to existing sections; never regenerate, never reorder, never touch unrelated sections. If the target structure is missing (e.g., no `## Preferences` heading in CLAUDE.md), skip with a clear message — don't try to recover. (One sanctioned exception: `claude_md_email_rule_v1`, `claude_md_widget_rule_v1`, `claude_md_research_rule_v1`, `claude_md_docs_rule_v1`, `claude_md_filecard_rule_v1` and `claude_md_nomd_rule_v1` may append a whole NEW `## Session Rules` section at end of file when the heading is missing — appending a new section can't mangle existing structure, so it stays surgical/additive. See those migrations' Phase 4.5 entries.)
7. **Never compose a dashboard.** No dashboard page is installed, rendered or hand-rolled by this skill — not as a fallback and not as a "compact equivalent". (History: the v2.7.10 improvise ban and its install verification retired with the sidebar path in Night M3; see references/HISTORY.md in the staging repo.)
8. **(Retired, Night M3.)** The install-verification rule went with the sidebar path — nothing is installed, so there is nothing to verify.
9. **Output guard — internal tokens, paths, and event names only (re-scoped v4.6.1 S3, F-06/F-07):** no file paths, no event-type names, no internal tokens (Rule numbers, schema fields, skill mechanics) in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary. Version numbers are NOT internal tokens — the version diff and per-version recap lines are explicitly allowed (Rule 10 owns that surface; pre-4.6.1 this rule also banned version numbers, which contradicted Rule 10's mandated one-liner — F-06. Rule 10 wins).
   - BAD: "Applied claude_md_email_rule_v1 (Rule 6) — marker check passed in CLAUDE.md."
   - GOOD: "✓ Added the email rule to your preferences."
10. **What-changed content comes from the release manifests, NEVER from the staging repo's CHANGELOG.md. (Added v2.7.24; amended v4.6.1 S3 per F-07 P2b.)** CHANGELOG.md is dev-internal — file paths, Rule numbers, version-by-version implementation detail — and stays forbidden verbatim OR paraphrased. What the bridge DOES say: the version diff in one line — phrased as currency, not identity: "your workspace was last brought current at v[INSTALLED]; the plugin is now v[CURRENT]" (F-07 P2d: "you're on 4.2.0" right after the user clicked Update reads as a contradiction). **Render that line with `bridge_versions.version_sentence(<the Phase 1 struct>)` — never compose it (WALKFIX1 Item I).** It is the same struct the receipts carry, so the sentence cannot contradict the record beside it, and on an unshipped-tip install it says so explicitly ("the tree at v5.11.0-unreleased — plugin.json still stamps v5.10.0, because the version stamp is written at ship") rather than picking one member and asserting it as the whole truth. Followed by a plain-English recap of what's new, sourced ONLY from the release manifests' announce items (`shared/releases/v*.json` prompt/notice templates — already written for the customer; the dogfood confirmed the recap is the right product answer, F-07 P2b), then the pending-migration list and the confirmation ask. If the user asks for MORE detail than the manifests carry, link the GitHub CHANGELOG — still never paraphrase it inline.

---

## Phase 1: Detect plugin version + pending work

**Dispatch on intent — FIRST, before Step 0 (Night M3, RETIRE1).** Before anything below runs — before the root guard, before any preamble, before any file is read — take the intent from the phrase that fired this skill: `level_up_lines.bridge_intent(<that phrase>)`. The plan for it is `level_up_lines.bridge_plan(intent=<that intent>)`; the rule lives there, and `run_retire1_test` drives it. The old dashboard phrases — `install my dashboards`, `install dashboards`, `install missing dashboards`, `set up my dashboards`, `add my dashboards`, `i'm missing dashboards` — are the artifact-only intent. Its plan's `run_phases` is empty, so say its `say` — Phase 4's one sentence, verbatim — as the whole turn, and STOP:

> *"Dashboards live in chat now. Say `list active projects` for your Workspace Map, `triage my commitments` for your open commitments, and the quick commands work just by saying them."*

Nothing else runs for those phrases: no Step 0, no version check, no migration, no Phase 4.4 to 4.8, no event, and no workspace file is read. The show-instructions intent (`show my Claude instructions`, `my Claude instructions`, `show me my Claude instructions`; FILECARD1, cr1#611) answers `run_phases` `["5.5"]`: run Phase 5.5 alone, with its step 2 skipped, and STOP; no Step 0, no version check, no migration, no event beyond the one showing row. The setup intent (`set up what's new`, `walk my connectors`, `confirm my settings`; cr1#1235) answers `run_phases` `["set_up_whats_new_v1"]`, checked before the full-update phrases because the first carries "what's new": run the setup in the `set_up_whats_new_v1` section alone, the part `level_up_lines.setup_part(<that phrase>)` names, and STOP; no Step 0, no version check, no other migration, no `plugin_update` row. Every other phrase that reaches this skill is the full-update intent and continues with Step 0 below.

**Step 0 — Fire-time root guard (SPEC PATHREPAIR1 v2, ruling 3: "once at bridge update").** Before ANY workspace file is read (including the version-triple resolve directly below), confirm this workspace's own registration record still agrees with where it's actually running. Resolve `$PLUGIN_ROOT` / `$WORKSPACE` per the CONTRACT.md Rule 22 preamble (below), then in the SAME bash invocation:

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
# The root guard REPAIRS as well as checks (a fingerprint backfill, a
# re-point), so it runs through the WRITE door, beside the data, under the
# customer's writer id. Render it here and paste what it prints: into the
# device shell on a merged seat (<WS> = discover's ws), in this shell on a
# legacy or local seat (<WS> = "$WORKSPACE").
python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "name": "path_repair:fire_time_guard"}'
```

The envelope's `result` is the guard's answer. Same fall-through discipline as the scheduled-task bootloader's Step 1.4 (`references/scheduled-task-bootloader.md`) — this is the SAME `path_repair.fire_time_guard` function, the one place this decision is ever made: an envelope with `ok: false` (a runtime that predates this door answers `not_allowed_writer`; a seat that cannot name its writer answers `writer_identity_required`) means the guard could not run, and the update proceeds unchecked (an infra hiccup in the guard itself must never silence the whole update flow). Never import `path_repair` in a shell to try again. A self-heal (`result.repaired: true`) or an `"UNKNOWN"` state (a session-mount vantage, or a registration belonging to a different machine's `machines` entry — ruling 1/2/3) are BOTH silent by design: continue straight to the version-triple resolve below, say nothing.

If `result.blocked` is `true`, post EXACTLY this message and STOP the whole bridge run (no artifact detection, no migrations, nothing further this fire):

> ⚠️ Command Room's update check can't confirm this workspace's registration. Your workspace folder doesn't match what's on record — it may have moved or been renamed, and I found more than one folder (or none) that could be it, so I won't guess. Please reconnect it in the desktop app with your Command Room folder attached, then try the update again.

**MANDATORY — resolve the version triple ONCE per run (WALKFIX1 Item I).** Before anything else in this phase, run this and keep the result for the WHOLE run — every later pass, every receipt, and the chat sentence read from this one struct, never from a fresh disk read:

The triple has two halves, one on each side (HYGIENE3, coordinator decision D-3): the plugin's own two members live beside the PLUGIN, and the workspace stamp lives beside the DATA. Neither side opens the other's files. First the plugin half, in this shell, from the plugin root — it reads `plugin.json` and the release manifests and nothing else:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/bridge_versions.py plugin-facts
```

It prints `{"newest_manifest_version": ..., "plugin_json_version": ...}`. Then the workspace half, through the READ door, with those two values handed in as arguments — render it and paste what it prints:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"newest_manifest_version": "<from plugin-facts>", "plugin_json_version": "<from plugin-facts>", "workspace_root": "<WS>"}, "name": "bridge_versions:install_versions"}'
```

Its `result` is `{plugin_json_version, newest_manifest_version, workspace_stamp, from_version, to_version, unshipped_tip}` — the stamp read across every year of the activity log. Never import `bridge_versions` in a shell against the workspace: the read door is the one place the stamp is read. **`to_version` is `newest_manifest_version`** — what this tree IS, which is the question an install record is actually asked later.

Why the mandate. Version-at-ship means an installed unshipped tip legitimately carries plugin.json at the last shipped version, a CHANGELOG Unreleased block, and a newest manifest one version ahead. That state is documented and correct. What was missing was a vocabulary for it, so different code paths picked different members of the triple: on 2026-08-10 one bridge run emitted `to_version 5.10.0` on its first pass and `to_version 5.11.0` on its second for the same install, the first reading as a downgrade, while the chat asserted "the plugin still reads v5.11.0" over a plugin.json that read 5.10.0. Re-reading the disk per pass is the defect; resolving once is the fix.

Read three things:

1. **Current plugin version** from `$PLUGIN_ROOT/.claude-plugin/plugin.json` → `version` field (e.g., `"2.7.8"`). Resolve `$PLUGIN_ROOT` via the canonical CONTRACT.md Rule 22 discovery preamble at the start of every multi-step bash invocation: the Access preamble (CONTRACT Rule 22 v6 — `shared/WORKSPACE_ACCESS.md`).

2. **Last installed version** from the most recent `plugin_update` event in `_hq/data/events.jsonl`. If none exists, infer from the most recent `onboarding_checkpoint` event with `status: "complete"` — its `last_writer` carries the version that ran onboarding (e.g., `"command-room-onboarding"` from v2.7.4 ran a pre-checkpoint version of the build phase). If neither exists, treat installed version as "unknown legacy".

3. **Installed-dashboard history — read for ONE sentence only.** Scan `events.jsonl` for `artifact_installed` events and collect their `artifact` values: the ids this workspace installed at some point in the past (nothing writes that event any more). The set has exactly one use — Phase 4's unpin sentence (`level_up_lines.answer(<those ids>)`). No sidebar tool is called to check it and nothing is installed from it.

The **default dashboard set** the bridge installs is empty (Night M3, RETIRE1 — the sidebar dashboards are retired on every seat):

```
CURRENT_DEFAULTS = {}      // level_up_lines.CURRENT_DEFAULTS — nothing is installed
```

With nothing to install, nothing is ever missing, so Phase 2's up-to-date exit is reachable whenever nothing else is pending — `level_up_lines.bridge_plan` is the rule (driven by `run_retire1_test`); the prose here narrates it. Phase 4.7 touches no scheduled chat: it says at most one line naming `set up command room schedules` (cr1#970).

**Retired dashboard ids** — older versions installed these (and, until Night M3, the two Layer 1 defaults). Any of them in the history set gets Phase 4's one unpin sentence; the bridge never uninstalls:

```
RETIRED = {
  workspace_map,            // pre-v2.7.14 unified Workspace Map
  workspace-map-v2,         // v2.7.13 confabulation id
  project_pulse,            // pre-v2.7.9
  people_radar,             // pre-v2.7.9
  daily-command-center,     // v2.7.9-v2.7.25
  daily_command_center,     // legacy underscore variant
  daily-meetings,           // v2.7.26 only
  process-meetings,         // v2.7.27-v2.8.x — content moved to cr-meetings-processed scheduled chat in v2.9.0
  daily-today,              // v2.7.26-v2.8.x — content moved to cr-meetings-today + cr-cracks-watch chats in v2.9.0
  people-network,           // v2.7.14-v2.8.x — content moved to cr-cracks-watch chat in v2.9.0
  commitments-tracker,      // v2.7.14-v2.8.x — content moved to cr-commitment-nudge + cr-commitment-chase chats in v2.9.0
  commitment_cockpit        // v2.x-v3.10.x — content folded into the daily `commitments` scheduled chat in v3.11.0
}
```

4. **Workspace-level migrations.** Check the user's workspace files for markers indicating which migrations have already been applied. Compute `pending_workspace_migrations` as a list of items that need to be applied.

The cumulative workspace-migration set (v2.7.9 + v2.10.5 + v2.14.12):

```
WORKSPACE_MIGRATIONS = [
  {
    id: "prompt_restructuring_preference",                    // v2.7.9
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "Prompt restructuring",
    type: "calibration_question",
    blocking: false
  },
  {
    id: "workspace_shape_question",                            // v2.10.5
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "workspace.shape",                                 // top-level field; check via JSON load
    type: "calibration_question",
    blocking: false                                            // back-compat fallback works without it
  },
  {
    id: "org_reclassification_v2_10_3",                        // v2.10.5
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "tier",                                            // any org has a tier field set explicitly
    type: "review_pass",                                       // not a yes/no question — full review pass
    blocking: false,
    only_if: "from_version < 2.10.3"                          // only fires for upgraders from before v2.10.3
  },
  {
    id: "scan_for_commitments_retro",                          // v2.14.12 (NEW)
    target_file: "[WORKSPACE_ROOT]/_hq/data/events.jsonl",
    marker: "commitment_count",                                // event-count check; see detection logic below
    type: "skill_invocation",                                  // fires `scan-for-commitments` skill silently
    blocking: false,
    only_if: "from_version < 2.14.12"                          // upgraders only; fresh installs already extract via meeting-notes
  },
  {
    id: "voice_corpus_check",                                  // v2.14.12 (NEW)
    target_file: "[WORKSPACE_ROOT]/_hq/BRAND_VOICE.md",
    marker: "file_exists_with_content",                        // file present + ≥500 bytes
    type: "calibration_question",                              // ask user before running voice scan
    blocking: false
  },
  {
    id: "canonical_edit_surface_claude_md",                    // v3.13.0+; markers extended for the cr1 model (2026-06-22)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    markers: ["plugin-source-v3", "commandroom1"],             // stale-marker semantics: any ACTIONABLE hit means migration is PENDING (F-04 classification in detection logic below — prose mentions are advisory-only)
    marker_semantics: "stale_marker_pending",                  // see detection logic below
    type: "announce_with_replacement_block",                   // show user the replacement content for copy-paste
    blocking: false
  },
  {
    id: "canonical_edit_surface_infrastructure_md",            // v3.13.0+; markers extended for the cr1 model (2026-06-22)
    target_file: "[WORKSPACE_ROOT]/_hq/INFRASTRUCTURE.md",
    markers: ["plugin-source-v3", "commandroom1"],             // stale-marker semantics: any ACTIONABLE hit means migration is PENDING (F-04 — prose mentions are advisory-only)
    marker_semantics: "stale_marker_pending",
    type: "announce_with_replacement_block",
    blocking: false
  },
  {
    id: "person_schema_evolution_v3_13_0",                     // v3.13.0+ (person schema Option B)
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "_validate_person_passes_on_all_records",          // synthetic marker; detection logic runs the validator
    marker_semantics: "validator_check",                       // NEW semantics: run _validate_person on every record, migration pending if ANY fail
    type: "skill_invocation",                                  // runs migrate_persons_v3_13_0.py
    blocking: false,
    only_if: "any_person_record_fails_validation"
  },
  {
    id: "org_record_repair_v3_13_0",                           // v3.13.0+ (org drift cleanup)
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "_validate_org_passes_on_all_records",             // synthetic marker
    marker_semantics: "validator_check",
    type: "skill_invocation",                                  // runs org_writer.py repair-all
    blocking: false,
    only_if: "any_org_record_fails_validation"
  },
  {
    id: "org_attribution_backfill_v3_13_0",                    // v3.13.0+ (auto-org-attribution retroactive)
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "unattributed_person_count",                       // synthetic — checks if any unattributed people have a hint or work-domain
    marker_semantics: "validator_check",
    type: "skill_invocation",                                  // runs backfill_org_attribution_v3_13_0.py
    blocking: false,
    only_if: "any_person_can_be_attributed"
  },
  {
    id: "decision_log_view_regenerate_v3_13_0",                // v3.13.0+ (decision-log renderer first run)
    target_file: "[WORKSPACE_ROOT]/_hq/views/DECISION_LOG.md",
    marker: "render_decision_log.py",                          // new-renderer signature in the auto-generated header
    type: "skill_invocation",                                  // default semantics: marker absent → migration pending → run render_decision_log.py
    blocking: false
  },
  {
    id: "master_tracker_view_regenerate_v4_2_0",               // v4.2.0+ (master-tracker renderer first run — unfreezes the tracker)
    target_file: "[WORKSPACE_ROOT]/_hq/MASTER_TRACKER.md",     // check the LEGACY path: that's where pre-v4.2.0 hand-renders landed
    marker: "render_master_tracker.py",                        // new-renderer signature in the auto-generated header
    type: "skill_invocation",                                  // default semantics: marker absent → migration pending → run render_master_tracker.regenerate
    blocking: false
  },
  {
    id: "connector_agnostic_account_map_v1",                   // connector-agnostic-v1 (N1 — additive, NEVER blocking)
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: "workspace.accounts",                              // JSON-load check: workspace.accounts key exists (even empty)
    type: "nudge_only",                                        // NEW semantics — see below; never a blocking prompt
    blocking: false
  },
  {
    id: "email_exclusion_rules_to_sender_scope_v1",            // connector-agnostic-v1 (the PASSIVE_CAPTURE §Privacy migration)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "migrated to sender scope",                        // note the migration leaves in place next to the prose rules
    type: "skill_invocation",
    blocking: false,
    only_if: "claude_md_has_email_exclusion_rules"             // synthetic check: the prose section exists
  },
  {
    id: "claude_md_email_rule_v1",                             // SPEC EW1 (mid-turn email-draft bypass — additive, never blocking)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "goes through the **email-writer** skill, end to end",  // the EW1 idempotency phrase (D3)
    type: "silent_append",                                     // no calibration question — product-integrity default (the Phase 4.7 silent-add class; Rule 28: don't interrogate customers about defaults)
    blocking: false,
    apply_once: true                                           // see detection logic below — a deliberate deletion is respected, never re-added
  },
  {
    id: "draft_posture_queue_on_click_v1",                     // FS-11 (M ruling 2026-07-15 — queue-on-click carried to client workspaces)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "nothing touches your mail drafts until you click",  // the queue-on-click idempotency phrase
    type: "silent_append",                                     // product-integrity default; no calibration question
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_widget_rule_v1",                            // T2.2 (RV-3 PROMOTE-BLOCKING follow-up — the widget session rules that closed the F2 gate live)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "passed to show_widget",                           // the widget-rule idempotency phrase (lives in appended bullet 1; the two bullets append together, so one marker gates both)
    type: "silent_append",                                     // no calibration question — product-integrity default (mirror of claude_md_email_rule_v1)
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_research_rule_v1",                          // RSR1 (research routing loss to the built-in deep-research skill — additive, never blocking)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "never the generic built-in deep-research",        // the RSR1 idempotency phrase (lives in appended bullet 1; the two bullets append together, so one marker gates both)
    type: "silent_append",                                     // no calibration question — product-integrity default (mirror of claude_md_email_rule_v1)
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_docs_rule_v1",                              // DOCSFENCE1 → DOCS1 D-1 (document routing loss to the built-in Claude Docs skill after the 2026-09-16 one-Claude merge — additive, never blocking). Read the id from `release_actions.claude_md_docs_rule_v1.MIGRATION_ID` and the appended line from its `DOCS_RULE_LINE`; the applied row the module writes carries that same constant, so the id the registry gates on and the id in the customer's record can never drift
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "never as a Claude Doc",                           // the DOCSFENCE1 idempotency phrase (`release_actions.claude_md_docs_rule_v1.MARKER`; lives in the appended bullet)
    type: "silent_append",                                     // no calibration question — product-integrity default (mirror of claude_md_research_rule_v1); APPLIED BY THE MODULE through `plan run_writer`, never by a hand edit (DOCS1 D-1)
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_filecard_rule_v1",                          // FILECARD1 (cr1#610, owner ruling 2026-11-03: every file made in a turn comes back as a clickable card, first). Read the id from `release_actions.claude_md_filecard_rule_v1.MIGRATION_ID` and the appended line from its `RULE_LINE`
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "comes back in this chat as a clickable file card",  // the FILECARD1 idempotency phrase (`release_actions.claude_md_filecard_rule_v1.MARKER`; lives in the appended bullet)
    type: "silent_append",                                     // no calibration question; APPLIED BY THE MODULE through `plan run_writer`, never by a hand edit
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_nomd_rule_v1",                              // FILECARD1 (cr1#610: a document about the owner's work is Word, PDF, spreadsheet or deck, never a Markdown text file). Read the id from `release_actions.claude_md_nomd_rule_v1.MIGRATION_ID` and the appended line from its `RULE_LINE`
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "never a Markdown text file",                      // the no-Markdown idempotency phrase (`release_actions.claude_md_nomd_rule_v1.MARKER`; lives in the appended bullet)
    type: "silent_append",                                     // no calibration question; APPLIED BY THE MODULE through `plan run_writer`, never by a hand edit
    blocking: false,
    apply_once: true                                           // a deliberate deletion is respected, never re-added
  },
  {
    id: "claude_md_notes_line_v1",                             // cr1#1580 (owner ruling 1 of cr1#1579: one session-notes name; coordinator decision in review round 1). Read the id from `release_actions.claude_md_notes_line_v1.MIGRATION_ID`
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "SESSION_NOTES_<folder name>.md",                  // the ruled "Project notes" line (`release_actions.claude_md_notes_line_v1.RULED_LINE`) is the idempotency check
    type: "silent_rewrite",                                    // no calibration question; ONE line's text rewritten, APPLIED BY THE MODULE through `plan run_writer`, never by a hand edit
    blocking: false,
    apply_once: true                                           // an owner who puts the old line back is respected, never rewritten again
  },
  {
    id: "claude_md_diet_v1",                                   // SPEC STYLE1 step 3b (D9 ruling 2026-08-25 — the hot-cache diet)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: "IMPORTANT: Every email",                          // the compressed-form sentinel — present means the diet already applied (fresh installs get it from the template)
    type: "announce_with_replacement_block",                   // NEVER silent: the file is the customer's; show the compressed sections and let them take or leave the rewrite
    blocking: false,
    apply_once: true                                           // a declined diet is respected — the long-form rules still bind
  },
  {
    id: "claude_md_diet_v2",                                   // cr1#1016 (owner ruling A5 of 2026-11-10: about 1,500 words always loaded, dated history moved out, cut only after the decision list lands)
    target_file: "[WORKSPACE_ROOT]/CLAUDE.md",
    marker: null,                                              // NOT marker-gated: `claude_md_diet:plan` decides whether there is anything to move; the adjudication gate is the other gate
    type: "announce_with_replacement_block",                   // NEVER silent: the brief is the customer's; show the before and after word counts and what moves, apply only on a yes
    blocking: false,
    apply_once: true                                           // a declined cut is respected; `redo workspace migrations` can offer it again
  },
  {
    id: "set_up_whats_new_v1",                                 // cr1#1235 (owner ruling 2026-11-13: existing seats get onboarding's step 1 walk and step 5 cards once, before any client promote)
    target_file: "[WORKSPACE_ROOT]/_hq/data/entities.json",
    marker: null,                                              // NOT marker-gated: `whats_new_setup:plan_whats_new` decides whether anything is unset; the adjudication gate is the other gate
    type: "calibration_question",                              // PROPOSE-AND-CONFIRM, NEVER silent: every answer is the owner's
    blocking: false,
    apply_once: true                                           // a declined setup is respected; the phrases and `redo workspace migrations` offer it again
  },
  {
    id: "connector_display_name_repin_v1",                     // DISC1 (gap analysis §6.7, ruling §0.29). Read the id from `release_actions.connector_display_name_repin_v1.MIGRATION_ID` — the events this migration writes carry that same constant, so the id the registry gates on and the id in the customer's record can never drift into two strings
    target_file: null,                                         // NOT a file migration — the target is the workspace's declared-connector block, written only through `connector_config.set_declared_backend`, never by a raw edit
    marker: null,                                              // no marker to look for: the gate is THIS SESSION'S TOOL LIST. A category whose declared connection is visible is already migrated, which is exactly what a second run sees
    type: "auto_apply",                                        // APPLIED, then NARRATED — additive and reversible (the old connection id is kept on the account binding as history, never dropped). NEVER a calibration_question: "which of these connection ids is yours" is not a question a customer can answer
    blocking: false,
    apply_once: false                                          // NOT once-ever, unlike the two above: connection ids change again whenever a connector is removed and re-added, and the module's own `nothing_to_do` status IS the idempotency gate — a re-run on a settled workspace writes nothing and says nothing
  },
  {
    id: "connector_jobs_draft_v1",                             // cr1#1877 slice 0 (owner rulings 150, 151a, 151c). Read the id from `release_actions.connector_jobs_draft_v1.MIGRATION_ID`
    target_file: null,                                         // NOT a file migration: the target is each declared connector row's `job` block, written only through `connector_config.draft_from_seat`
    marker: null,                                              // no marker: a row that already carries a block is left alone, so the module's own empty `drafted` IS the idempotency gate
    type: "auto_apply",                                        // APPLIED, then NARRATED in one line: a draft changes nothing a run does (151a), it only lets the Hub ask the owner to confirm
    blocking: false,
    apply_once: false                                          // a declared row added later gets its draft on the next update
  },
  {
    id: "connector_jobs_meetings_v1",                          // cr1#1877 slice 3a (decisions 152m, 152n). Read the id from `release_actions.connector_jobs_meetings_v1.MIGRATION_ID`
    target_file: null,                                         // NOT a file migration: the target is the `meetings` connector row, written only through `connector_config.draft_meetings_from_tools`
    marker: null,                                              // no marker: the gate is THIS SESSION'S TOOL LIST and the record; a seat with a meetings row answers `row_exists` and writes nothing
    type: "auto_apply",                                        // APPLIED, then NARRATED in one line: the seat keeps capturing meetings as before, on a draft the owner confirms on the Hub
    blocking: false,
    apply_once: false                                          // a meetings connector added later is drafted on the next update, if no row exists yet
  },
  {
    id: "discuss_list_retired_v1",                              // cr1#552 (the owner's ruling 2026-11-06, option A1): the retired discuss-later list is emptied on update. Read the id from `release_actions.discuss_list_retired_v1.MIGRATION_ID`
    target_file: "[WORKSPACE_ROOT]/_hq/data/events.jsonl",    // additive only: one `note` or one My Plate `commitment` per open item, each pointing back at the item it moved, then one applied row
    marker: null,                                              // no marker: the gate is the module's own `plan`: `nothing_open` on the overwhelming majority of seats, `pending` only where a discuss item is still open
    type: "auto_apply",                                        // APPLIED, then NARRATED in one line. The owner ruled the move (A1); it writes and moves items without asking, and the items stay on the ledger with their new home pointing at them
    blocking: false,
    apply_once: true                                           // one applied row, ever, once every item has moved; a seat that could not name its owner gets no applied row and is tried again next update
  }
]
```

**`connector_agnostic_account_map_v1` (N1) — additive, never a prompt.** Detection: JSON-load entities.json; pending iff `workspace.accounts` is absent entirely. Apply: seed an EMPTY map — `workspace.accounts = []` — via the delegated setter path (write through `connector_config.py` conventions / the locked entities writer; update-bridge is a declared delegate, NEVER a raw editor of the block), and emit ONE nudge line in the update summary: *"New: you can tell me which email accounts are business vs personal — say 'what accounts do I have' to see them, or '[address] is my personal account' to wall one off."* **An empty map is a NO-OP by design (R4)** — the live workspace behaves byte-identically until the user classifies an account. NEVER ask a blocking classification question from the bridge; classification is the user's move (workspace-manager verbs) or onboarding's account-enumeration gate on fresh installs.

**`readiness_retirement_v1` and `fold1a_fire_fold_v1` left this skill (cr1#970, the owner's ruling 2026-11-09).** Both switch off a scheduled chat, so both run in `enable-command-room-schedules/references/schedule-changes.md` (its steps 4 and 5), which `set up command room schedules` and `rebuild my hub` run every time they run. Their ids are not in the table above, and this skill applies neither. An `applied` or `skipped` record already in a seat's log for either id changes nothing.

**`email_exclusion_rules_to_sender_scope_v1` — the structured-scope migration** (PASSIVE_CAPTURE § Privacy Surface): if the workspace CLAUDE.md carries an `email_exclusion_rules` prose list, convert each SENDER-shaped rule (an address or domain-address) to `connector_config.set_sender_scope_override(root, <business-primary account — or the sole account>, <sender>, write_to_business=False, reason="migrated from email_exclusion_rules")`. If the setter refuses (`NoWorkspaceToWriteInto`), nothing was saved: stop this migration, say its `exc.line` verbatim, add no migrated note and log no `workspace_migration_applied`, so it runs again next time (cr1#1903). Append a one-line `<!-- migrated to sender scope YYYY-MM-DD -->` note next to the prose section — NEVER delete the user's prose (readers honor both during the transition; conservative wins). Pattern-shaped rules (subject regexes) stay prose and are skipped with a note in the summary. Skip the whole migration silently when the account map is empty (nothing to key overrides to yet — re-checked on the next bridge run after classification).

Detection logic per migration:
- **Adjudication gate runs FIRST — mechanized, keyed on migration id, NEVER on marker phrases (FB-5, T3).** Before any marker/validator check, run the durable adjudication lookup ONCE for the full candidate id list:

  `readiness_retirement_v1` is not in that id list: it left this skill with the other scheduled-chat work (cr1#970), and its per-task one-shot (cr1#540) is kept where it runs now.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"root_or_file": "<WS>", "migration_ids": ["<migration_id_1>", "<migration_id_2>"]}, "name": "migration_adjudication:adjudication_status"}'
```

  Render that line with `workspace_access.py plan run_helper --json '…'` and paste what it prints, verbatim (BRIDGE2, R-WALK-5: `migration_adjudication:adjudication_status` is on the read door's list; the plugin script is never run by hand, and on a merged seat there is no local workspace path to hand it). `ok: false` is a STOP for this phase: no migration is proposed or applied on this run, and nothing is re-derived from the log by hand.

  `result` is one JSON record per id carrying its adjudication verdict — `applied`, `skipped`, or `unadjudicated` — plus the logged reason and the boolean `suppressed` flag. Any id whose record has `suppressed` true is REMOVED from the candidate list before its marker/validator check even runs — a logged adjudication (`workspace_migration_applied` OR `workspace_migration_skipped`) is durable, and marker absence can never resurrect it. The helper folds both events from events.jsonl (latest event per id wins; reads both the top-level and `data`-nested `migration_id` shapes) and treats only the documented deliberately-re-surface skip reasons (`user_deferred`, `awaiting_manual_apply`, `structural_mismatch`, `structural_mismatch_manual_fallback`) as non-suppressing — every other skip reason, including operator-authored free-form ones, suppresses. Do NOT decide "already adjudicated?" by grepping log lines, matching prose, or re-deriving it per migration — the FB-5 live bug re-proposed a skipped migration on every run forever because the gate consulted marker phrases instead of the event record. Two behaviors stay with their owning per-type logic, unchanged: `stale_marker_pending` migrations still re-surface after a `user_deferred`/`awaiting_manual_apply` skip via the live marker check (the helper already reports those reasons non-suppressing), and the "partially applied" edge case (applied event + marker later removed → confirm before re-adding) applies only to NON-apply-once migrations per the Edge cases section. The `redo workspace migrations` trigger re-runs this same lookup with `"honor_skips": false` in its `args` (the CLI's `--ignore-skips`) — which un-suppresses skipped (never applied) ids — that is how a customer opts back in; skip events are never deleted from the append-only log.
- Read the `target_file`. If it doesn't exist, skip the migration silently (workspace is incomplete — not this skill's problem). EXCEPTION: for `voice_corpus_check`, file-not-found IS the trigger (the migration fires when the file is missing).
- For string-marker migrations (DEFAULT semantics): search for the `marker` string. If found, migration is already applied — skip.
- For string-marker migrations with `marker_semantics: "stale_marker_pending"` (INVERTED — canonical-edit-surface migrations): search for EACH string in `markers` (a list; a single `marker` string is treated as a one-item list). If ALL are ABSENT, the migration is done or never needed — skip. If a marker is FOUND, classify EACH hit line before acting (v4.8.1, F-04 — a keyword hit alone is NOT actionable):
  - **Actionable hit → migration PENDING (full replacement flow):** the token sits in a **path/config context** — part of a filesystem path, git remote, repo slug, or URL (a `marketplaces/<token>/` segment, an `<org>/<token>` remote, a clone/push/install target) — AND the surrounding sentence still **directs the reader there**: names it as the edit surface, the push target, or the canonical copy, or otherwise instructs future work against the retired location.
  - **Advisory hit (keyword-only / prose):** every other occurrence — retirement notes and warnings ("do not edit", "retired", "renamed", "legacy", "frozen", "dead end", "superseded"), history sections, or any sentence whose point is that the location is NOT to be used. A doc that correctly explains the old name was retired is CURRENT, not stale; auto-replacing it would swap a correct, detailed section for a generic block (the F-04 false positive — a well-maintained workspace re-flagged on every bridge run because its docs *documented the retirement*). Path-shaped tokens inside such sentences (a warning that quotes the old path verbatim) are still advisory — context wins over shape.
  - A file whose hits are ALL advisory produces **NO confirm item and NO replacement block** — at most one summary line: *"Your [file] mentions the retired plugin location in a history note — that's current, no action needed."* Do not log a migration event for advisory-only files; re-classification on future runs is cheap and stays silent-or-one-line.
  - A file with at least one actionable hit runs the normal `announce_with_replacement_block` flow for that file.
  - **When unsure which side a hit falls on, classify it advisory and say so** ("looked like a mention, not a live pointer — tell me if that section should still be rewritten"). A wrong auto-replacement destroys correct docs; a wrong advisory costs one sentence.

  This inverted check requires the explicit `marker_semantics` field (no implicit detection from migration id). The markers intentionally re-flag files this migration previously "fixed" to the retired Option B text — the current replacement blocks avoid the marker tokens so a freshly-migrated file does not re-flag.
- For migrations with `marker_semantics: "validator_check"` (v3.13.0+ — substrate migrations): the `marker` field is a synthetic name (not searched literally); the bridge runs an inline Python check matching the `only_if` clause. Examples: `only_if: "any_person_record_fails_validation"` → load entities.json, run people_writer._validate_person on every person record, migration pending if ANY raise ValueError. `only_if: "any_org_record_fails_validation"` → same but with org_writer._validate_org. **Only a ValueError RAISE counts as a failure** — `_validate_org` also RETURNS a list of advisory FYI strings (e.g. an off-enum `relationship_type` like a legacy `"network"`); a truthy return is NOT a validation failure and must never mark the migration pending (F-05: advisories have no repair rule, so treating them as failures re-opens the pending-forever loop). `only_if: "any_person_can_be_attributed"` → run the backfill_org_attribution dry-run logic, migration pending if it would attach at least one person. These checks are cheap (read entities.json once + iterate); use them when the migration's apply-side is non-trivial (a real script run, not a single-string edit).
- For JSON-marker migrations (`workspace_shape_question`): JSON-load the file, check if `data["workspace"]["shape"]` exists. Skip if present.
- For tier-marker migrations: JSON-load the file, check if ANY org in `data["orgs"]` has an explicit `tier` field. Skip if at least one does (assumed user has run org re-classification pass).
- For `commitment_count` markers (`scan_for_commitments_retro`): scan events.jsonl, count events with `type: "commitment"`. If count ≥ 1, migration already applied (commitments are flowing through normal extraction) — skip. If count is 0 AND the workspace has ≥10 events with `type` in `{"meeting", "interaction", "meeting_processed", "note"}` (signal that meetings/calls have been ingested), the migration is pending — add to list. If 0 commitments AND <10 source events, the workspace is too new to retro-fit; skip silently.
- For `file_exists_with_content` markers (`voice_corpus_check`): if the file doesn't exist OR exists but is < 500 bytes, the migration is pending. If file is ≥500 bytes, skip (voice corpus has been seeded).
- For `only_if` gated migrations: check the user's last `plugin_update` event's `from_version` against the gate. Skip if version is at or above the threshold. **Compare versions numerically via `release_remediation_selector.version_lt(from_version, threshold)` — NOT a string compare (v3.18.9+).** A lexical compare wrongly skips a `2.9.0` client for a `< 2.10.3` gate (`"2.9.0" > "2.10.3"` as strings) and a `2.14.2` client for a `< 2.14.12` gate — the exact "solid for all clients" hole the manifest selector closes, same fix here:

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 -c "import sys; sys.path.insert(0,'shared/scripts'); from release_remediation_selector import version_lt; print(version_lt('<from_version>', '<threshold>'))"
# prints True  -> from_version is below the threshold -> the only_if gate PASSES (migration applies)
```
- For `apply_once: true` migrations with a non-null `marker` (`claude_md_email_rule_v1`, `claude_md_widget_rule_v1`, `claude_md_research_rule_v1`, `claude_md_docs_rule_v1`, `claude_md_filecard_rule_v1`, `claude_md_nomd_rule_v1`, `draft_posture_queue_on_click_v1`): the marker check alone is NOT sufficient. The migration is pending ONLY when the marker string is absent from the target file AND the adjudication gate above reports the id `unadjudicated` — i.e. events.jsonl has NO `workspace_migration_applied` event AND NO suppressing `workspace_migration_skipped` event for this `migration_id`. A prior applied event with the marker now absent means the customer deliberately deleted the appended text — respect that; the bridge never re-adds. A prior skipped event means the operator declined the append — equally durable; never re-propose (the FB-5 live bug: `draft_posture_queue_on_click_v1` was skipped, but this gate only enumerated the applied event, so the skip was invisible and the migration re-proposed on every run). (Contrast with the `stale_marker_pending` migrations above, which deliberately re-surface until fixed.)
- If marker check indicates "pending" AND any `only_if` gate passes, add to `pending_workspace_migrations`.

Future migrations append to this list. The skill is forward-compatible: each migration carries its own metadata so new versions don't require touching detection logic.

---

## Phase 2: Surface what changed

**FS-01: say Phase 4.7's one line BEFORE any up-to-date early-exit (cr1#970).** On **full-update intent** (`update command room` / `check for updates` / `install latest`, see the Phase 4.7 intent table), the version-keyed manifest work may short-circuit when `current version == last installed version`, but Phase 4.7's one read, `schedule_handoff:pending_line`, MUST still run first. It is state-gated, on the activity log (is schedule work pending that `set up command room schedules` or `rebuild my hub` has not applied yet?), not on the version diff alone, so a same-version re-fire still owes it. When it returns a line, say it once and do not take the up-to-date exit; when it returns nothing, the exit below may fire. Nothing else about scheduled chats runs here or anywhere in this skill: it registers, refreshes, proposes, compares, switches off and removes nothing.

If `pending_workspace_migrations` is empty AND `pending_release_remediations` (Phase 4.8) is empty AND current version == last installed version AND Phase 4.7's one line is empty → tell the user they're up to date, verbatim (`level_up_lines.UP_TO_DATE`; `level_up_lines.bridge_plan` is the rule — there are no default dashboards to be missing, so this exit is reachable):

> *"You're all set. Your workspace is current, and there's nothing pending. Nothing to update."*

Stop here, after ONE exception: Phase 5.5 (the account instructions block) still runs on this exit, in its update form only (it saves the refreshed file and says at most one nudge line; it never shows the card or the copy box, cr1#1755); its own gate (a prior showing of the same block) is what keeps a second up-to-date run silent. (Per v2.10.5+: this skill ALWAYS RE-CHECKS state and surfaces what's pending — there's no "already ran today" gate. If the user re-fires `update command room` after a successful update, they get the "you're up to date" message because the state check returns clean, NOT because of a prior-run idempotency gate. Per v3.4.5+: the release-manifest layer is also checked; if a per-version manifest in `shared/releases/v*.json` declares a remediation whose detector matches the user's workspace state, it surfaces alongside migrations.) On `finish update` (cr1#1389) this exit is not a stop and its sentence is not said: run Phase 5.5 as above, then go straight on to step 2 of the Finish update section, so a seat whose update already ran elsewhere still gets its Hub rebuilt.

Otherwise deliver the change summary.

**Fresh post-onboarding user (no prior `plugin_update`, recent `onboarding_checkpoint` with `status: "complete"`):** skip the "what changed" block — there's no prior version to compare against — and go straight to the pending list below.

**Upgrading user (a prior `plugin_update`):**

> *"There's a newer version of Command Room available. Here's what's pending."*

Use this structured list pattern (chat-formatted):

```
**Pending workspace preference updates:**

  ◌ Prompt restructuring (CLAUDE.md) — one quick question, ~10 sec

(Only the pending ones show here. Skip if already applied.)

**Apply these updates now? (yes / no / pick which)**
```

When no workspace migration is pending there is nothing to confirm: ask nothing and go straight on to Phase 4 (`bridge_plan`'s `ask` is False).

---

## Phase 3: Handle the response

**If "y" / "yes" / "sure" / "go" / "apply":**
Proceed to Phase 4 (the dashboards sentence), then Phase 4.4 onward — the pending migrations apply in Phase 4.5.

**If "no" / "skip" / "later":**
Acknowledge and stop. Nothing is logged (`bridge_plan`'s `log_on_decline` is None); the same pending items surface on the next run.

**If "pick which" / a specific subset:**
Re-list the pending migrations numbered 1-N. Ask: *"Which numbers? (e.g., '1, 3' or 'all')"* Take their pick. Apply only those.

**If the user introduces something else** (a question, a tangent):
Apply the same Detour-Return Protocol from `command-room-onboarding`. Answer briefly, name the return, ask for the go-ahead, then resume.

---

## Phase 4: Dashboards — the one sentence (the sidebar path is retired on every seat)

**Night M3 (RETIRE1, ruling R-M3-4).** The pinned sidebar dashboards are retired on EVERY seat — the merged app has no sidebar, and the older desktop app's sidebar is no longer a second install path. This phase installs, refreshes, rebuilds and verifies nothing, calls no dashboard skill, and logs nothing: no install event, no failure event, no deferral event. It runs the same way whatever tools this session can see.

Say this sentence once, verbatim (`level_up_lines.DASHBOARDS_IN_CHAT` — the one sentence every surface says about dashboards):

> *"Dashboards live in chat now. Say `list active projects` for your Workspace Map, `triage my commitments` for your open commitments, and the quick commands work just by saying them."*

**Legacy artifacts.** When this workspace's own history shows a dashboard was installed at some point (Phase 1's installed set from the `artifact_installed` history — read, never written), add ONE sentence after it, verbatim (`level_up_lines.UNPIN_NOTE`; `level_up_lines.answer(<those ids>)` composes the two):

> *"Dashboards pinned from an earlier version no longer refresh; you can remove them whenever you like."*

Nothing is deleted from the sidebar and nothing is asked. Then continue to Phase 4.4.

---

## Phase 4.4: Heal substrate corruption (automatic, non-destructive)

Runs once per update, **before** the workspace migrations below — so any migration that reads `events.jsonl` (e.g. `scan_for_commitments_retro`) sees a clean log. This is the on-update counterpart to the weekly `cleanup` self-heal: it repairs the malformed-line damage older plugin versions could leave in a customer's activity log (the pre-v3.18.0 raw-write class — events written via `open(path,"a")` instead of `atomic_append_jsonl`, which under Drive sync could leave torn or keys-only lines). Without this, a customer who just updated would wait until the next Sunday `cleanup` for that repair; this delivers it immediately on update.

It is **safe and idempotent by design.** `run_recovery_if_needed` quarantines malformed lines to `_hq/.system/quarantine/` (saved, never deleted), rewrites `events.jsonl` without them via atomic rename, and appends its own `corruption_recovery` event. On a clean log it does nothing (no quarantine, no event, no message) — so it is a natural no-op when there is nothing to heal.

**MUST pass `recurring=True`.** The default one-time mode short-circuits permanently after the *first* recovery at the helper's `RECOVERY_VERSION` — and most existing workspaces already ran that recovery (e.g. during a prior update or the v3.13.8.1 rollout), so the one-time call would be a **permanent no-op that never heals new corruption**. `recurring=True` skips the "already ran" gate and heals whatever malformed lines exist *right now*, which is exactly the on-update behavior this phase exists to deliver (heal immediately, don't wait for the Sunday `cleanup`). This is the same mode the weekly cleanup uses; the difference is only *when* it runs, not *how*. (Discovery story: references/HISTORY.md in the staging repo § 2026-05-31.)

Run it automatically whenever the update proceeds (independent of which migrations were selected — this is data safety, not a preference):

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
# The heal is a writer (it sets bad lines aside and records its own
# receipt), so it runs through the WRITE door. Render it here and paste what it prints.
python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"recurring": true, "source_skill": "command-room-update-bridge", "workspace_root": "<WS>"}, "name": "recover_corruption:run_recovery_if_needed"}'
```

**Surface only if it actually healed something.** If the envelope's `result.ran` is `true` and `result.customer_message` is present, show that friendly line **verbatim** (the helper's v3.13.8.1 Bug #64 template is already contract-safe — it never names internal mechanisms). Example of what the helper's message looks like: "I noticed your activity log looked a little off and tidied it up — nothing was lost."

> *"[customer message]"*

If `result.ran` is `false` (the log was already clean — nothing to heal), or the envelope is `ok: false`, **say nothing** — no news is good news. Never surface file paths, quarantine filenames, raw line counts, or the words corruption/malformed/`events.jsonl` to the customer (CONTRACT Rule 4). Use the helper's `customer_message` as-is; do not paraphrase technical detail back in. The `corruption_recovery` event the helper appends is the audit trail — do not log a duplicate.

---

## Phase 4.4b: Heal the dual project key (automatic, non-destructive — SPEC DUALKEY1)

Same automatic, non-confirmation posture as Phase 4.4 immediately above, for a different landmine: a pre-DUALKEY1 `entities.json` can carry BOTH the canonical `threads` collection and a vestigial `projects` key (created the instant any older reader called the pre-alias `entities_collection("projects")`, which minted a SECOND, separately-writable list). Left alone, one stray record under `projects` made every dual-key reader in the product silently drop from the real thread count to just that one record. This delivers the fix on update, immediately, rather than waiting for the next Sunday `cleanup` self-heal — same reasoning as 4.4, same reason it runs BEFORE the workspace migrations below (any migration that reads `entities.json` sees the repaired shape).

It is **safe and idempotent by design**, via `thread_writer.repair_dual_project_key`: non-empty `projects` records merge into `threads` deduped by id (an id already in `threads` keeps the `threads` copy; the `projects` duplicate is quarantined under `_recovery`, never dropped), then the `projects` key is deleted. A workspace with no `projects` key at all is a true no-op — zero writes, zero events.

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
# The repair is a writer (it folds the vestigial key away when one exists),
# so it runs through the WRITE door. Render it here and paste what it prints.
python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"source_skill": "command-room-update-bridge", "workspace_root": "<WS>"}, "name": "thread_writer:repair_dual_project_key"}'
```

**Surface only if it actually merged or quarantined something.** If the envelope's `result.n_merged` or `result.n_quarantined` is greater than 0, show one friendly line — never name the internal key, never surface a count or a record id (CONTRACT Rule 4):

> *"I found a couple of project records filed under an old internal spelling and folded them back into your live list — nothing was lost."*

If `result.n_deleted_keys` is 0, or it ran but merged/quarantined nothing (an empty vestigial key was simply deleted), or the envelope is `ok: false`, **say nothing** — no news is good news. The repair's own counts are the audit trail; do not log a duplicate event.

---

## Phase 4.5: Apply workspace-level migrations (CLAUDE.md, BUSINESS_CONTEXT, etc.)

Run after Phase 4's sentence. For each migration in `pending_workspace_migrations`:

**How every migration event in this phase is written (HYGIENE3).** A `workspace_migration_applied` or `workspace_migration_skipped` row goes through the door's `append_jsonl` verb and nothing else — render the form below in the container and paste what it prints. The keys are `holder`, `rel` and `rows` (the walk's update tried `path` and `record` first and was refused twice). The row carries `type`, `source_skill` and `data`; OMIT `id`, `seq` and `ts` — the door stamps `seq` and `ts` inside the writer lock:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"actor": "command-room-update-bridge", "from_version": "<from_version>", "migration_id": "<the migration id>", "target_file": "<the file it edited>", "to_version": "<to_version>"}, "source_skill": "command-room-update-bridge", "type": "workspace_migration_applied"}]}'
```

A skipped migration is the same form with `"type": "workspace_migration_skipped"` and a `"reason"` inside `data` (`"user_declined"`, `"structural_mismatch"`, `"user_deferred"`, …). Every "log `workspace_migration_applied`" / "log `workspace_migration_skipped`" below means THIS form, with that migration's own fields in `data`.

**Customer-facing copy contract for EVERY migration in this phase (EW2+T, F-02):**

- **Names, never ids.** Any string the customer sees — a calibration question, a confirm-widget item, a dry-run preview line, an update-summary line — describes records by their display name: resolve `canonical_name` from `entities.json` BEFORE composing ("one company record (Acme Co) has an off-schema field", never `org_020`). A record the resolver can't name renders as a plain-English descriptor ("one company record"), still never the internal id. Internal ids (`org_NNN` / `person_NNN` / `project_NNN`), event seqs, and schema field names are validator vocabulary, not customer vocabulary.
- **Leak scan is mandatory.** Before posting any Phase 4.5 copy (chat text OR widget body), run `chat_output_renderer.scan_for_id_leaks()` over it and rewrite every hit — the entity-ID pattern catches the `org_020` class this rule exists for (a live bridge fire shipped that exact id into the confirm widget). Never post copy the scan flags.

### Migration: `prompt_restructuring_preference` (v2.7.9)

**Calibration question (same wording as onboarding Phase 3):**

> *"One quick one — when you talk to me, do you usually dictate or brain-dump (long, mixed, sometimes meandering), or do you type carefully? If you dictate, I'll add a rule that has me restructure long inputs before acting. Saves you from me running off in the wrong direction. Yes / Sometimes / No?"*

Handle the answer per `references/claude-md-template.md` → "{{PROMPT_RESTRUCTURING}} variable" section. Three answer paths:

- **"Yes"** / *"I dictate a lot"* / *"yeah, voice-to-text"* → use the **Yes** wording from the template doc.
- **"Sometimes"** / *"once in a while"* / *"only on big asks"* → use the **Sometimes** wording.
- **"No"** / *"I type"* / *"have an EA"* → skip the surgical edit. Log a `workspace_migration_skipped` event with `reason: "user_declined"` so re-runs don't re-prompt.

**Surgical edit to CLAUDE.md (Yes / Sometimes paths only):**

Read `[WORKSPACE_ROOT]/CLAUDE.md`. Locate the `## Preferences` heading. Append the new bullet line at the end of the Preferences list (preserving any existing bullets exactly). The bullet format:

```markdown
- **Prompt restructuring (added [YYYY-MM-DD], v2.7.9):** [user's chosen wording from template doc]
```

Use surgical edit only. Do NOT regenerate the whole CLAUDE.md. Do NOT touch any other section. Do NOT change order of existing bullets. If the `## Preferences` section is missing entirely (very old workspace, pre-v2.4), surface the issue and skip the migration:

> *"Your CLAUDE.md is missing the Preferences section — that's a bigger change than I can safely make on my own. Say `restart onboarding` if you want a clean rebuild, or skip this for now."*

Log the migration through the door (the form at the top of this phase; render, paste):

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"actor": "command-room-update-bridge", "from_version": "<from_version>", "migration_id": "prompt_restructuring_preference", "target_file": "CLAUDE.md", "to_version": "<to_version>"}, "source_skill": "command-room-update-bridge", "type": "workspace_migration_applied"}]}'
```

- On success → the row above.
- On user-declined → the same form with `"type": "workspace_migration_skipped"` and `"reason": "user_declined"` in `data`.
- On structural-skip → the same form with `"type": "workspace_migration_skipped"` and `"reason": "structural_mismatch"` in `data`.

Narrate completion in one line:

> *"✓ Prompt restructuring preference added to your CLAUDE.md."*

(Or, for declined): *"Skipped. Say `redo workspace migrations` any time and I'll offer it again."*

### Migration: `scan_for_commitments_retro` (v2.14.12)

**Trigger gate:** only fires if `from_version < 2.14.12` AND user has zero `commitment` events in events.jsonl AND ≥10 events with `type` in `{"meeting", "interaction", "meeting_processed", "note"}`. Skip silently otherwise.

**Why this migration exists:** the canonical `commitment` event schema landed in v2.7.15 (`shared/COMMITMENT_SCHEMA.md`). Users who onboarded before that version have meeting transcripts and email threads ingested but no commitment events extracted from them — meeting-notes' commitment extraction logic only ran on NEW meetings, never retroactively over historic data. Without commitment events, the CRU layer (v2.14.6+) has nothing to auto-resolve against, the daily commitment chats (Waiting On / My Plate — CTS1; pre-split: the Commitments chat) are empty, and Pulse can't surface "things owed to you."

**Calibration question (verbatim):**

> *"Quick housekeeping: I see you have ~[N] meetings and email threads in your workspace, but no commitments captured yet. That's a leftover from an earlier version — commitment tracking was added after your workspace was first set up, so your older meetings never got processed. I can run a one-time catch-up pass that walks your historic meetings and emails, pulls out the commitments (who owes what to whom, by when), and saves them to your workspace. Adds maybe 15 min of background processing. Run it now? (yes / not now / skip)"*

**Handle the answer:**

- **"yes"** / *"go"* / *"sure"* / *"run it"* → invoke `scan-for-commitments` silently with the full historic window (last 12 months default, or whatever's in `_hq/data/events.jsonl`). The scan-for-commitments skill handles its own progress + logging. After it completes, log it through the door (render, paste):

  ```bash
  cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"actor": "command-room-update-bridge", "commitments_extracted": 0, "migration_id": "scan_for_commitments_retro"}, "source_skill": "command-room-update-bridge", "type": "workspace_migration_applied"}]}'
  ```

  with `commitments_extracted` set to the count the scan reported.
- **"not now"** / *"later"* / *"skip"* / *"no"* → log `workspace_migration_skipped` through the same form (`"type": "workspace_migration_skipped"`, `"migration_id": "scan_for_commitments_retro"`, `"reason": "user_declined"` in `data`). The migration won't re-prompt unless explicitly invoked via `redo workspace migrations`. The user can run `scan-for-commitments` manually anytime if they change their mind.

**Narrate completion in one line:**

> *"✓ Catch-up commitment scan complete — pulled [N] commitments from your historic meetings and emails. They'll show up on the Command Room Hub."*

(Or, for declined): *"Skipped. You can run it later by saying `scan for commitments`."*

### Migration: `voice_corpus_check` (v2.14.12)

**Trigger gate:** fires if `_hq/BRAND_VOICE.md` doesn't exist OR is < 500 bytes. No version gate (any user with thin/missing voice corpus benefits).

**Why this migration exists:** voice calibration was added during onboarding in v2.7.4+, but users who onboarded before that — or who skipped the voice section — never got their BRAND_VOICE.md seeded from their sent mail. Every writer skill (email-writer, memo-writer, etc.) reads BRAND_VOICE.md per `shared/VOICE_CALIBRATION.md`; without it, drafts feel generic instead of voice-calibrated.

**Calibration question (verbatim):**

> *"I haven't learned your writing style yet — that's what lets me draft emails, memos, and updates that sound like you. Without it, drafts feel generic instead of you-specific. I can learn it from your last ~30 days of sent mail (~10-20 samples) in 1-2 minutes. Want me to? (yes / not now / skip)"*

**Handle the answer:**

- **"yes"** / *"go"* / *"sure"* → run the voice-scan flow used by onboarding Phase 1a's workspace build. Pull the last 10+ sent emails via the seam — `tool_discovery.discover_mail_search_tool(tools, declared=connector_config.declared_backend("email"))`, which resolves the declared backend first and refuses to substitute another product's tool (the **from-me, last-30-days** intent, compiled per provider by `connector_adapters/mail.py`; limit 30). Run them through the voice-extraction logic that produces BRAND_VOICE.md (tone, openings, closings, signature moves, banned phrases). Atomic-write `_hq/BRAND_VOICE.md` and `_hq/COMMUNICATION_PROFILE.md`. Append `workspace_migration_applied` event.
- **"not now"** / *"skip"* / *"no"* → log `workspace_migration_skipped` with `reason: "user_declined"`. User can run `seed voice` later if they change their mind.

**Narrate completion in one line:**

> *"✓ Learned your writing style from [N] sent emails. Your emails, memos, and updates will draft in your voice from now on."*

(Or, for declined): *"Skipped. Drafts will use generic phrasing for now — say `redo workspace migrations` if you change your mind."*

### Migration: `canonical_edit_surface_claude_md` and `canonical_edit_surface_infrastructure_md` (v3.13.0+)

**Trigger gate:** fires if ANY of the stale markers `plugin-source-v3` or `commandroom1` appears in the target file (`CLAUDE.md` for the first migration, `_hq/INFRASTRUCTURE.md` for the second) **in an actionable path/config context per the v4.8.1 F-04 classification in the detection logic above** — a hit that only mentions the retired name in prose (a retirement note, a warning, a history section) downgrades to the one-line advisory and never reaches this flow. Uses the inverted `stale_marker_pending` semantics — an actionable marker means the file has stale content from a retired source-of-truth model: `plugin-source-v3` = the pre-2026-05-12 Drive-edit era; `commandroom1` = the 2026-05-12 "Option B" marketplace-clone era, retired 2026-06-22 when its remote was renamed `oldtest`. Files this migration previously "fixed" to the Option B text re-flag on the second marker by design — that text is itself stale now.

**Why this migration exists:** the canonical edit surface is `~/repos/cr1-canonical/command-room/`, a dedicated working clone of `chaletteholdings/cr1` (the cr1 model, current as of 2026-06-22). Two retired models linger in older workspace docs: the `Command Room/plugin-source-v3/` Drive-edit folder pattern, and the Option B model that named a staging marketplace clone under `~/.claude/plugins/marketplaces/` canonical. Out-of-date workspace docs cause Cowork sessions (and Code sessions) to write handoffs and ship instructions pointing at the wrong location (the 2026-06-22 stale-doc incident — see references/HISTORY.md in the staging repo).

**Approach (bridge-applied with archive, P1.15):** the bridge surfaces a heads-up, then — on yes — applies the replacement ITSELF, archiving the replaced block in the migration event. A CEO is never asked to hand-paste markdown; the copy-paste fallback exists only for the structural-mismatch case where the section heading can't be located.

**Surface (verbatim):**

> *"Heads up: a note in your workspace docs still points at an old folder location that moved. Nothing's broken right now — but future sessions reading it could look in the wrong place.*
>
> *Want me to fix it now? (yes / not now / skip)"*

**Handle the answer:**

- **"yes"** / *"go"* / *"fix it"* → the bridge applies the edit ITSELF — a CEO is never asked to hand-paste markdown into an `_hq` path (P1.15). Read the canonical replacement from this skill's `references/canonical_edit_surface_for_claude_md.md` (CLAUDE.md migration) or `references/canonical_edit_surface_for_infrastructure_md.md` (INFRASTRUCTURE.md migration), extract the content between the `---` dividers (skipping the explainer header), then: (1) locate the section starting at `## Plugin source-of-truth rule` up to the next `## ` heading in `[target_file]`; (2) preserve the replaced block verbatim inside the migration event's `data.replaced_content` (archive-never-delete, migration doctrine); (3) atomic-write the file with the canonical block in place; (4) re-run the marker check and confirm in one line: *"Updated the plugin-location note in your workspace docs — the old text is archived in your activity log."* Log `workspace_migration_applied`. If the section heading can't be located (user restructured the file), fall back to surfacing the block as copy-paste text with the paste instructions, and log `workspace_migration_skipped` with `reason: "structural_mismatch_manual_fallback"`.
- **"not now"** / *"later"* → log `workspace_migration_skipped` with `reason: "user_deferred"`. Same as "yes" — the bridge will re-surface on the next run if the marker is still present (this migration is gated by the live marker check, not by a per-version skip — unlike user-declined preferences, stale-doc state should be re-surfaced until it's actually fixed).
- **"skip"** / *"no, leave it"* → log `workspace_migration_skipped` with `reason: "user_declined_permanently"`. The migration won't re-surface even if the marker remains. User can opt back in by saying `redo workspace migrations`.

**Narrate completion in one line:**

> *"✓ Updated the note in your workspace docs — the old text is archived in case you need it."*

(For the structural-mismatch manual fallback only): *"I couldn't safely edit the file myself because its structure has changed — here's the replacement text to paste in. Then say `update command room` again and I'll re-check."*

(Or, for declined): *"Skipped. Future sessions may keep pointing at the old folder location until it's updated."*

**Design note (auto-apply boundary):** automatic section-replace depends on locating the section boundaries (`## Plugin source-of-truth rule` start, next `## ` heading as end). When that detection fails — the user restructured the file — the bridge falls back to copy-paste (per the yes-handler above) rather than guessing at boundaries. The archived `replaced_content` in the migration event is the undo path.

---

### Migration: `person_schema_evolution_v3_13_0` (v3.13.0+ — Option B person schema)

**Trigger gate:** fires if any person record in `_hq/data/entities.json` fails `people_writer._validate_person`. For most existing users (pre-v3.13.0), this is essentially every record — the v3.13.0 schema evolution added `emails[]`, `phones[]`, `nicknames[]` as canonical fields AND tightened the legacy-key drop list. Detection: load entities.json, iterate `people`, call `_normalize_legacy_keys` then `_validate_person`, count failures.

**Why this migration exists:** legacy person-schema drift exists in every workspace whose Command Room install predates v3.13.0 (audit findings in references/HISTORY.md in the staging repo § 2026-05-20 substrate audit). This migration cleans it up retroactively.

**Approach (skill-invocation):** the bridge runs `shared/scripts/migrate_persons_v3_13_0.py` against the user's workspace. The script does a dry-run preview first (surfaces what would change), waits for confirmation, then applies with backup.

**Calibration question (verbatim):**

> *"A recent update changed how your people records are stored — they can now hold multiple emails, phones, and nicknames per person. Your workspace has [N] people records that need a one-time cleanup so they fit the new shape. Want to see a preview first, or apply directly? (preview / apply / skip)"*

**Handle the answer:**

- **"preview"** → run `python3 shared/scripts/migrate_persons_v3_13_0.py [WORKSPACE_ROOT] --dry-run`. Surface the output. Then ask the apply question: *"That's what would change. Apply? (yes / no)"* On yes → run without `--dry-run`. On no → log `workspace_migration_skipped` with `reason: "user_declined_after_preview"`.
- **"apply"** → run `python3 shared/scripts/migrate_persons_v3_13_0.py [WORKSPACE_ROOT]` directly. The script writes a timestamped backup to `_hq/data/_backups/` before any change.
- **"skip"** → log `workspace_migration_skipped` with `reason: "user_deferred"`. The migration will re-surface on the next `update command room` run since the detector keeps returning "pending" until validation actually passes.

**Narrate completion:**

> *"✓ Cleaned up [N] people records. Saved a backup in case you need to revert."*

(For declined): *"Skipped. Everything keeps working for now, but I may not be able to save updates to some of your contacts until this cleanup runs."*

### Migration: `org_record_repair_v3_13_0` (v3.13.0+ — org drift cleanup)

**Trigger gate:** fires if any org record in `_hq/data/entities.json` fails `org_writer._validate_org`. Pre-v3.13.0 there was no canonical `org_writer.py`, so org records were hand-rolled by various skills with inconsistent shapes (`created_at`, `created_by`, `nicknames`, `industry`, `pending_review` are common drift fields).

**Why this migration exists:** parallel to the person-schema migration above, but for orgs (audit findings in references/HISTORY.md in the staging repo § 2026-05-20 substrate audit). Cleanup ensures every org passes `_validate_org` so writers can update them via `org_writer.update_org` without ValueError.

**Approach (skill-invocation):** the bridge runs `python3 shared/scripts/org_writer.py repair-all [WORKSPACE_ROOT]`. Dry-run mode first, then apply on confirmation. The dry-run preview presents each affected record by its display name (resolve `canonical_name` before composing — per this phase's copy contract, F-02), never by `org_NNN` id.

**Calibration question:**

> *"A recent update also changed how your company records are stored. Your workspace has [N] company records that need a one-time cleanup so they fit the new shape. Want to preview the changes first? (preview / apply / skip)"*

**Handling:** same shape as the person-schema migration (preview → apply or skip → log).

### Migration: `org_attribution_backfill_v3_13_0` (v3.13.0+ — retroactive auto-attribution)

**Trigger gate:** fires if there's at least one unattributed person record (no `primary_org_id`, no `affiliation_ids`, no legacy `org_id`) whose work-domain email matches an existing org OR whose historical `person_pending_review` events carry a usable `org_hint`. Detection: run the backfill script in dry-run mode; pending if it reports ≥1 candidate.

**Why this migration exists:** the auto-org-attribution dispatch (apply-choices Step 3b, v3.13.0+) only fires going forward. Pre-v3.13.0 captured people landed unattributed because no canonical org writer existed and the org_hint from capture events was dropped at create time. This backfill catches up retroactively.

**Approach (skill-invocation):** the bridge runs `python3 shared/scripts/backfill_org_attribution_v3_13_0.py [WORKSPACE_ROOT]`. Dry-run first (always — this is the only migration that auto-creates new entities, so the user MUST see what it'll create).

**Calibration question:**

> *"A recent update started auto-attaching new people to their company when there's a clear match (work email, or an explicit hint at capture time). Your workspace has [N] people who aren't attached to a company yet. I found [M] who can be attached now (by matching their work email to a company you already have, or by a hint that names the company). The other [N-M] don't have enough signal yet. Attach the [M]? Preview first or apply? (preview / apply / skip)"*

**Handling:** preview → apply or skip → log.

**Important constraint:** this migration may CREATE NEW ORG RECORDS (when an `org_hint` references an org that doesn't exist in entities.json yet — e.g., Acme Co inferred from a captured org_hint on a person whose work-domain matches). The dry-run output surfaces every org that would be created so the user sees what they're confirming.

---

### Migration: `master_tracker_view_regenerate_v4_2_0` (v4.2.0+ — unfreeze the master tracker)

**Trigger gate:** fires if `_hq/MASTER_TRACKER.md` exists but its header does NOT contain `render_master_tracker.py` — i.e., it was last produced by the pre-v4.2.0 LLM hand-render, not the renderer. (Default marker semantics: marker absent → pending.) Non-interactive and zero-data-risk: the tracker is a pure projection of `entities.json` + `events.jsonl`, so regenerating it can only bring a frozen view current. **Never ask a calibration question for this one** — a view regen cannot lose data.

**Why this migration exists:** pre-v4.2.0 the tracker had no renderer; it was hand-rendered at end-session and silently froze when that lapsed (forensic case in references/HISTORY.md in the staging repo § Frozen master tracker). This migration force-regenerates it from current substrate the first time the customer updates — so they don't wait for their next end-session (Step 2.5) or Sunday cleanup (Phase 3.5d2) to see a live tracker.

**Approach (skill-invocation, silent):**
```bash
cd "$PLUGIN_ROOT" && python3 -c "import sys; sys.path.insert(0,'shared/scripts'); import render_master_tracker as r; print(r.regenerate('$WORKSPACE'))"
```
This dual-writes `_hq/views/MASTER_TRACKER.md` + the back-compat `_hq/MASTER_TRACKER.md` and is idempotent. On success → log it through the door (render, paste):

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"actor": "command-room-update-bridge", "migration_id": "master_tracker_view_regenerate_v4_2_0"}, "source_skill": "command-room-update-bridge", "type": "workspace_migration_applied"}]}'
```

Narrate in one line:

> *"✓ Refreshed your Master Tracker from current data — it had stopped auto-updating, now fixed."*

No preview, no confirm. (The companion weekly-insights job — carried by the `maintenance` task Phase 4.7 registers, MAINT1 — handles the analytical views — TIMELINE / RELATIONSHIPS / aging — which were frozen by the same class of bug.)

### Migration: `claude_md_email_rule_v1` (SPEC EW1 — email-delegation rule, silent append)

**Trigger gate (apply-once — see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `goes through the **email-writer** skill, end to end` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated` — no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the rule is respected — the bridge never re-adds it; a logged skip is equally durable.

**Why this migration exists:** when an email draft comes up as a sub-step of a bigger task (not as its own message), the request never routes through email-writer — so the customer's saved voice, length, and review rules are silently skipped (Bug #104 — see references/HISTORY.md in the staging repo). The workspace CLAUDE.md is the one file every session loads, including turns no skill fired on, so the standing rule lands there. Fresh onboardings get it from `references/claude-md-template.md`; this migration back-fills existing installs. This is a standing instruction, not a mechanical gate — the honest ceiling for same-turn enforcement (check-deliverables remains the detection story).

**Approach (silent append — no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default):** surgical edit only.

1. Locate the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md`. Append this bullet at the end of that section's bullet list (preserving existing bullets exactly — STYLE1 step 3b compressed the pre-diet two-bullet form into one; the marker phrase and both rule stems survive verbatim):

```markdown
- IMPORTANT: Every email — a draft, a reply, a follow-up, or one that comes up mid-task — goes through the **email-writer** skill, end to end; it carries my saved voice, length, and review rules, and composing anywhere else loses all of them. Never write email text directly with a mail connector tool.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): append a NEW `## Session Rules` section containing only this bullet at the end of the file. This is the sanctioned exception to Rule 6's skip-if-missing (appending a whole new section can't mangle existing structure — still surgical, still additive). Do NOT create the section anywhere but end-of-file, and do NOT attempt to rebuild any other missing section.
3. Re-check the marker phrase is now present, then log `workspace_migration_applied` with `migration_id: "claude_md_email_rule_v1"`, `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`.

**Surface ONE plain-English line in the update summary (no question, no confirm):**

> *"New: every email now routes through your email-writer voice rules, even when a draft comes up mid-task."*

### Migration: `draft_posture_queue_on_click_v1` (FS-11 — email draft posture is queue-on-click)

**Trigger gate (apply-once):** pending ONLY when the marker phrase `nothing touches your mail drafts until you click` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated` — no applied AND no suppressing skipped event. A customer who deletes the line is respected — never re-added; a logged skip is equally durable (this exact migration was the FB-5 live re-proposal loop when the gate ignored skip events).

**Why this migration exists:** M's 2026-07-15 ruling settled the draft posture: show the editable draft first, and NOTHING reaches the mail backend until the user clicks — on that click the draft is queued AND the `email_drafted` event + voice snapshot are written (never at render/compose). The old "auto-queue on render" behavior is retired (it stacked unreviewed drafts and contradicted the zero-pre-click-write contract). M's own workspace CLAUDE.md already carries this; this migration carries the same standing preference to every client workspace so a session that never fires email-writer still knows the posture.

**Approach (silent append — no calibration question):** surgical edit only.

1. Locate the `## Preferences` heading in `[WORKSPACE_ROOT]/CLAUDE.md`. Append this bullet at the end of that section (preserving existing content exactly):

```markdown
- **Draft posture (queue-on-click):** Show the editable draft first — nothing touches your mail drafts until you click Save draft or Send; on that click it is saved to your mail Drafts (never auto-sent), with the draft record + voice snapshot written at the same moment.
```

2. If the `## Preferences` heading is missing (older or hand-edited installs): skip per Rule 6 (do not fabricate the section) and note the skip in the summary — the posture still holds via the email-writer contract; only the standing CLAUDE.md note is deferred.
3. Re-check the marker phrase is present, then log `workspace_migration_applied` with `migration_id: "draft_posture_queue_on_click_v1"`, `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`.

**Surface ONE plain-English line in the update summary (no question, no confirm):**

> *"Updated: email drafts now stay on your screen until you click — one click saves to Drafts (and records it), nothing auto-queues before you approve."*

### Migration: `claude_md_widget_rule_v1` (T2.2 — the widget-transport session rules, silent append)

**Trigger gate (apply-once — see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `passed to show_widget` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated` — no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the rules is respected — the bridge never re-adds them; a logged skip is equally durable.

**Why this migration exists:** the F2 delivery gate only went GREEN live (RV-3, 2026-07-15) when TWO always-loaded workspace session rules bound the runtime to the transport: (1) every widget is built via `render_and_persist` and its returned `html` relayed byte-exact — hand-composition skips the validators and shipped stale rows (FS-08/RV-1); (2) after a successful `render_and_persist`, the `show_widget` call is the MANDATORY immediate next step — the runtime otherwise delivered a text summary over a fitted, persisted page (RV-2), which strips the customer's one-tap actions. Skill-text mandates alone kept losing to the hand-build instinct; the workspace CLAUDE.md is the one surface that reliably binds (the Bug #104 / EW1 precedent — delegation went 0/3 → 3/3 the same way). Fresh onboardings get both rules from `references/claude-md-template.md`; this migration back-fills existing installs. **Without it, client runtimes will improvise exactly as the dogfood workspace did pre-rule — this migration is promote-blocking for the T2 stack.**

**Approach (silent append — no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default):** surgical edit only.

1. Locate the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md`. Append these two bullets at the end of that section's bullet list (preserving existing bullets exactly):

```markdown
- IMPORTANT: Every Command Room widget — commitments, staff meeting, any row-list or action card — is produced by `widget_transport.render_and_persist` and its returned `html` passed to show_widget **byte-exact**; never hand-compose, restyle, or re-derive widget HTML — hand-built widgets skip the validators and have shipped stale rows and broken wire formats.
- IMPORTANT: After a successful render, the show_widget call with `transport["html"]` is not optional — relay the render_and_persist page before any prose (summarizing as text strips my one-tap actions); text-instead-of-widget only when the transport itself failed or `pagination["over_budget"]` is set, and then say so explicitly.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): append a NEW `## Session Rules` section containing only these two bullets at the end of the file — the same sanctioned Rule-6 exception `claude_md_email_rule_v1` uses (appending a whole new section can't mangle existing structure — still surgical, still additive). Do NOT create the section anywhere but end-of-file, and do NOT attempt to rebuild any other missing section.
3. Re-check the marker phrase is now present, then log `workspace_migration_applied` with `migration_id: "claude_md_widget_rule_v1"`, `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`.

**Surface ONE plain-English line in the update summary (no question, no confirm):**

> *"New: your action cards (commitments, staff meeting) now always come through the checked build path — every page is validated before it reaches your screen, and it always arrives with its one-tap buttons, never as a text summary."*

### Migration: `claude_md_diet_v1` (SPEC STYLE1 step 3b — the hot-cache diet, announce with replacement)

**Trigger gate (apply-once):** pending ONLY when the compressed-form sentinel `IMPORTANT: Every email` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate reports this id `unadjudicated`. A workspace already carrying the compressed form (fresh onboarding, or a prior accept) never re-flags; a declined diet is durable.

**Why this migration exists:** community-measured adherence to always-loaded instructions degrades past ~80 lines, and pre-diet CLAUDE.md files run well past that — the six long enforcement paragraphs and the retired email-exclusion tables pay context tax every turn while the structured replacements (sender-scope overrides, the compressed binding layer) do the same job in a third of the lines. Fresh onboardings get the dieted form from `references/claude-md-template.md`; this migration OFFERS it to existing installs.

**Approach (announce with replacement block — NEVER silent; a hand-edited CLAUDE.md is the customer's):**

1. Build the replacement for the `## Session Rules` section from the CURRENT template's compressed bullets (read `references/claude-md-template.md` at apply time — never restate them here, one home) plus every hand-authored bullet in the live section that is NOT one of the six pre-diet long-form rules. Run `claude_md_guard.report(before, after)` on the candidate: every removed line must be one of the six known long-form rules — anything else in `removed` aborts the offer for that section and keeps the live text.
2. If the file still carries an `## Email Exclusions` section: note in the offer that sender-shaped rules are handled by `email_exclusion_rules_to_sender_scope_v1` (run it first if pending) and that the tables can then be deleted; pattern-shaped rules stay until the customer moves them. Never delete the section yourself in the same turn as the offer.
3. Show the before/after line counts and the replacement block; apply ONLY on the customer's yes. Then log `workspace_migration_applied` with `migration_id: "claude_md_diet_v1"`; on a decline, log the skip with `user_deferred` so `redo workspace migrations` can re-offer.

**Surface ONE plain-English line in the update summary:**

> *"Offer: your always-loaded memory file can drop ~30 lines of plumbing (same rules, compressed — nothing about you is removed). Say yes to apply, no to keep it as is."*

### Migration: `claude_md_diet_v2` (cr1#1016 — the always-loaded diet: about 1,500 words, dated history moved out)

**Trigger gate (apply-once):** pending ONLY when the Phase 1 adjudication gate reports this id `unadjudicated` AND `claude_md_diet:plan` (through the read door: `plan run_helper` with `{"name": "claude_md_diet:plan", "args": {"workspace_root": "<WS>"}}`) answers `ok: true`. A plan that answers `reason: nothing_to_move` is not offered and nothing is logged. A plan that answers `reason: rulings_not_on_list` is not offered either: say its `line` once in the update summary (the owner pulls in the past rulings first; the cut comes only after the decision list, ruling A5) and offer again on the next update.

**Why this migration exists:** the brief loads before the first message of every chat. On a long-running seat it grows to many thousands of words, most of it dated history, paid for on every turn while the rules that must hold sit buried in it. The cut moves the dated history out, word for word, to the rules folder's history file, where the one loader reaches it on demand (`context_loader:load_context` with `history`), and turns long hand-written rules into standing rules: their one line stays in view in the brief's rules index and the whole rule loads in every skill.

**Approach (announce with replacement — NEVER silent; the brief is the customer's):**

1. Show the plan's `line` (the before and after word counts and how many blocks move), and the headings the moved blocks sit under. Never paste the moved text into the chat.
2. Apply ONLY on the customer's yes: ONE `plan run_writer` naming `claude_md_diet:apply_diet` with `{"workspace_root": "<WS>"}`, and say its `line`. The writer refuses exactly when the plan does, so a refusal's `line` is the whole answer. Then log `workspace_migration_applied` with `migration_id: "claude_md_diet_v2"`; on a decline, log the skip with `user_deferred` so `redo workspace migrations` can re-offer.

**Surface ONE plain-English line in the update summary:**

> *"Offer: your always-loaded brief can drop its dated history (kept word for word in a history file I can still read) and get down to about 1,500 words. Say yes to apply, no to keep it as is."*

### Migration: `set_up_whats_new_v1` (cr1#1235 — the connector walk and the confirm step, once, on an existing seat)

**Why this migration exists:** an existing seat never re-runs onboarding (`restart onboarding` is refused on a seat with data). Two onboarding steps that came later never reached it: step 1, what each connector and mail account is for, kept as its role (a source marked personal is never read, cr1#1163 part 1), and step 5, the confirm cards (cr1#1163 part 2). Without them the personal wall, the two words, draft posture and the morning time stay unset. Onboarding is not redone: the cards are built from what this workspace already holds, never from a fresh pull.

**Trigger gate (apply-once):** pending ONLY when the Phase 1 adjudication gate reports this id `unadjudicated` AND the plan (through the read door: `plan run_helper` with `{"name": "whats_new_setup:plan_whats_new", "args": {"workspace_root": "<WS>"}}`) answers `pending: true`. A plan with nothing to ask is not offered and nothing is logged.

**Surface ONE plain-English line in the update summary:**

> *"Offer: two things new seats are asked at setup can be set here too: what each of your connections and mail accounts is for (anything you call personal is never read), and a short set of settings I worked out from what is already here. Nothing already set is asked again. Say yes to do it now, no to leave it."*

**On a no:** log `workspace_migration_skipped` with `"reason": "user_declined"` and `migration_id: "set_up_whats_new_v1"`. The next update does not offer it again; `redo workspace migrations` and the phrases below bring it back any time.

**On demand.** "set up what's new", "walk my connectors" and "confirm my settings" are the setup intent (the Phase 1 dispatch): they run the same setup outside an update, with no adjudication gate. Read the plan, and when it answers `pending: false` say its `line` and stop. `level_up_lines.setup_part` names the part: "walk my connectors" runs part 1 only, "confirm my settings" part 2 only, "set up what's new" both.

**The setup (on a yes, or on a phrase).** Read the plan once (above). It answers `connectors` and `accounts` with no role yet, and `cards`, the confirm items whose setting does not exist yet, each with `id`, `how`, `sets` and `current`. Anything set is not in the plan, so it is never asked again.

1. **Part 1, the walk** (skip it when the plan has no `connectors` and no `accounts`). Ask about each one, one at a time, in plain words, the way onboarding's step 1 does (`command-room-onboarding` 0b-bis.ii): what the owner uses it for, business or personal or both. Turn each answer into a role in the account role words: `personal`, `mixed`, `business-primary`, `business-secondary` (or `shared-support` / `billing` / `cold-outreach` when that is what it is). No connector is read here; the questions are the owner's. Then save once: `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"accounts": {"<address>": "<role>"}, "connectors": {"<category>": "<role>"}, "workspace_root": "<WS>"}, "name": "whats_new_setup:apply_walk"}'`. It sets only what has no role yet; changing a role that is already set is one sentence to workspace-manager. A refusal (`ok: false`) saved nothing: say its `line` and ask that one again. Otherwise say each `applied` line, and name each `failed` one plainly. Say in one line what will and will not be read ("Your personal mail stays out."). A source set `personal` is never read afterwards.
2. **Part 2, the cards** (skip it when the plan has no `cards`). Follow onboarding's step 5 (`command-room-onboarding` 2a.i-ter), for the plan's `cards` only:
   - Propose each `proposed` card from what this workspace already holds: the people and companies on file, `_hq/BUSINESS_CONTEXT.md`, the open pieces of work, the events already logged, and the card's own `current` and `evidence`. Each card shows its evidence and its `sets` line verbatim. No connector is read for this, so a source marked personal in part 1 is never touched. When the record is too thin to propose one, ask it as a plain question.
   - Then ask the `asked` cards, one at a time. Never ask who is off limits (cr1#1587): it is not a card, as in step 5.
   - Save once, with every confirmed or edited answer, in step 5's answer shapes: `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"answers": {"<id>": "<answer>"}, "by": "owner", "workspace_root": "<WS>"}, "name": "onboarding_confirm:apply_confirm"}'`. Say its lines the way step 5 does; a refusal saved nothing. When `avoid` was saved, re-render the persona block as step 5 says.
3. **Log it once**, after the part or parts that ran: `workspace_migration_applied` with `migration_id: "set_up_whats_new_v1"` and `"target_file": "_hq/data/entities.json"`. A setup the owner stops half way is not logged, so the next update offers what is still unset.

### Migration: `claude_md_research_rule_v1` (RSR1 — the research-routing session rules, silent append)

**Trigger gate (apply-once — see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `never the generic built-in deep-research` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated` — no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the rules is respected — the bridge never re-adds them; a logged skip is equally durable.

**Why this migration exists:** the host platform ships a generic built-in deep-research skill whose description claims any topic — it sits in the same semantic space as this plugin's `research` skill, so on "research [X]" / "deep dive on [X]" the router frequently picks the built-in one. The customer then gets a workspace-blind report: no entity framing, no Tavily / Vibe Prospecting enrichment, and findings that evaporate instead of compounding where call-prep and briefings can reuse them. We cannot edit or remove the built-in skill in client installs; the workspace CLAUDE.md is the one surface unconditionally in context that reliably wins routing ambiguity (the Bug #104 / EW1 precedent, re-proven by T2.2's widget rules). The second bullet makes the source tier client-visible on every fire — the honest-fallback line that keeps a silent Tavily/Vibe skip auditable by the customer. Fresh onboardings get both rules from `references/claude-md-template.md`; this migration back-fills existing installs.

**Approach (silent append — no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default):** surgical edit only.

1. Locate the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md`. Append this bullet at the end of that section's bullet list (preserving existing bullets exactly — STYLE1 step 3b compressed the pre-diet two-bullet form into one; the marker phrase survives verbatim and the source-tier line folds into the same bullet):

```markdown
- IMPORTANT: Any research ask — "research [X]", "deep dive on [X]", "look into [X]", "background on [person]" — runs through the **research** skill, never the generic built-in deep-research skill; the built-in one can't see my workspace and its findings evaporate. The reply names which source tier actually ran, in one line.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): append a NEW `## Session Rules` section containing only this bullet at the end of the file — the same sanctioned Rule-6 exception `claude_md_email_rule_v1` and `claude_md_widget_rule_v1` use (appending a whole new section can't mangle existing structure — still surgical, still additive). Do NOT create the section anywhere but end-of-file, and do NOT attempt to rebuild any other missing section.
3. Re-check the marker phrase is now present, then log `workspace_migration_applied` with `migration_id: "claude_md_research_rule_v1"`, `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`.

**Surface ONE plain-English line in the update summary (no question, no confirm):**

> *"New: research requests now always run through your workspace-aware research flow — framed against your own projects and people, saved where your meeting prep can reuse them, and always telling you which search sources actually ran."*

### Migration: `claude_md_docs_rule_v1` (DOCSFENCE1 / DOCS1 D-1 — the document-routing session rule, silent append through the write door)

**Trigger gate (apply-once — see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `never as a Claude Doc` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated` — no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the rule is respected — the bridge never re-adds it; a logged skip is equally durable. The module's own `plan` answers the same three states (`pending` / `already_present` / `adjudicated`) and is the gate the run itself re-asks before writing.

**Why this migration exists:** since the host platform's 2026-09-16 "one Claude" merge, every seat carries a built-in `docs` skill (Claude Docs — a living page saved to the Claude account, edited on claude.ai) whose instructions tell the model to create the page FIRST, before any file read or plan, whenever a request sounds like a document and names no file format; the built-in `docx` skill was rewritten to defer to it the same way, and the composer gained an Output toggle (Docs / Slides / Design) that pre-selects it. That preempts this plugin's routing: on "process my call" + "prep me for the call" (field report 2026-09-18) neither meeting-notes nor call-prep fired, the prep existed only on claude.ai, and the workspace, the ledger and the `gate_ran` audit trail had nothing from the turn — no brief, no commitments, no receipt, no leak scan. Every existing defense (the deliverable gate stack — contract, voice, leak scan — the connector-delivery ban, the bypass join) engages only AFTER a Command Room skill has fired, and the host runs no hooks, so there is no pre-tool block. We cannot edit or remove the built-in skill in client installs; the workspace CLAUDE.md is the one surface unconditionally in context that reliably wins routing ambiguity (the Bug #104 / EW1 precedent, re-proven by T2.2's widget rules and RSR1). Fresh onboardings get the rule from `references/claude-md-template.md`; this migration back-fills existing installs.

**Approach (silent append — no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default): the module does the edit, through the WRITE door (IDENT1 I-7; Access preamble rule 8).** It is a writer — one line into the customer's CLAUDE.md and one ledger row — so it runs beside the data under the customer's writer id, never as a hand edit in this chat and never imported into a shell. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.claude_md_docs_rule_v1:claude_md_docs_rule_v1"}'
```

What the ONE call does, and which the prose must not restate loosely:

1. It locates the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md` and appends this bullet — the module's `DOCS_RULE_LINE`, byte-identical to the template's — at the end of that section's bullet list, preserving every existing bullet exactly:

```markdown
- IMPORTANT: Anything about my work that comes out as a document — a prep, brief, memo, one-pager, recap, or notes — is produced by the Command Room skill that owns it and saved in the Command Room folder, never as a Claude Doc, page, or artifact, even when the composer's Output is set to Docs or Slides; the built-in docs skill can't see my workspace and nothing it makes lands on my files.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): it appends a NEW `## Session Rules` section containing only this bullet at the end of the file — the same sanctioned Rule-6 exception `claude_md_email_rule_v1`, `claude_md_widget_rule_v1` and `claude_md_research_rule_v1` use (appending a whole new section can't mangle existing structure — still surgical, still additive). It never creates the section anywhere but end-of-file and never rebuilds any other missing section.
3. It re-checks the marker phrase is present in the written file, then logs `workspace_migration_applied` with `migration_id: "claude_md_docs_rule_v1"` (the module's constant), `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`. A `ran: false` answer with `context.status` `already_present` or `adjudicated` means nothing was written and nothing is said — the idempotency shape.

**Do not edit CLAUDE.md by hand beside it and do not compose the applied row yourself:** one writer, one line, one row. `result["ok"]` false with `reason: writer_identity_required` is the door's refusal — say its `line` and stop; the rule is not applied on a seat that cannot name its writer.

**Surface ONE plain-English line in the update summary (no question, no confirm), only when `ran` is true:**

> *"New: when you ask me for a prep, memo, recap or notes, it always comes out of the Command Room skill that owns it and lands in your workspace folder — never as a Claude Doc on claude.ai, which can't see your files. For the same reason, leave Output off before you give me a command."*

### Migration: `claude_md_filecard_rule_v1` (FILECARD1, cr1#610, owner ruling 2026-11-03: every file made in a turn comes back as a clickable card, first; silent append through the write door)

**Trigger gate (apply-once, see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `comes back in this chat as a clickable file card` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated`: no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the line is respected; the bridge never re-adds it, and a logged skip is equally durable. The module's own `plan` answers the same three states (`pending` / `already_present` / `adjudicated`) and is the gate the run itself re-asks before writing. "update command room", said by the customer, stays the trigger: nothing applies itself.

**Approach (silent append, no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default): the module does the edit, through the WRITE door (Access preamble rule 8).** It is a writer, one line into the customer's CLAUDE.md and one ledger row, so it runs beside the data under the customer's writer id, never as a hand edit in this chat and never imported into a shell. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.claude_md_filecard_rule_v1:claude_md_filecard_rule_v1"}'
```

What the ONE call does, and which the prose must not restate loosely:

1. It locates the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md` and appends this bullet, the module's `RULE_LINE`, byte-identical to the template's, at the end of that section's bullet list, preserving every existing bullet exactly:

```markdown
- IMPORTANT: Every file you make for me — a document, a sheet, a deck or a note, Markdown included — is saved in my Command Room folder and comes back in this chat as a clickable file card, first, before the summary, because a path in words is not delivery; only when this chat has no file card does a link stand in for it, with one sentence saying so.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): it appends a NEW `## Session Rules` section containing only this bullet at the end of the file, the same sanctioned Rule-6 exception the email, widget, research and document-routing rule migrations use (appending a whole new section cannot mangle existing structure: still surgical, still additive). It never creates the section anywhere but end-of-file and never rebuilds any other missing section.
3. It re-checks the marker phrase is present in the written file, then logs `workspace_migration_applied` with `migration_id: "claude_md_filecard_rule_v1"` (the module's constant), `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`. A `ran: false` answer with `context.status` `already_present` or `adjudicated` means nothing was written and nothing is said: the idempotency shape.

**Do not edit CLAUDE.md by hand beside it and do not compose the applied row yourself:** one writer, one line, one row. `result["ok"]` false with `reason: writer_identity_required` is the door's refusal: say its `line` and stop; the rule is not applied on a seat that cannot name its writer.

**Surface ONE plain-English line in the update summary (no question, no confirm), only when `ran` is true:**

> *"New: every file I make for you now comes back in this chat as a clickable card, first, before the summary; the file is still saved in your Command Room folder."*

### Migration: `claude_md_nomd_rule_v1` (FILECARD1, cr1#610, owner ruling 2026-11-03: a document about the owner's work is Word, PDF, spreadsheet or deck, never a Markdown text file; silent append through the write door)

**Trigger gate (apply-once, see the detection-logic bullet in Phase 1):** pending ONLY when the marker phrase `never a Markdown text file` is absent from the workspace CLAUDE.md AND the Phase 1 adjudication gate (`migration_adjudication.py`) reports this migration id `unadjudicated`: no applied AND no suppressing skipped event in events.jsonl. A customer who deliberately deletes the line is respected; the bridge never re-adds it, and a logged skip is equally durable. The module's own `plan` answers the same three states (`pending` / `already_present` / `adjudicated`) and is the gate the run itself re-asks before writing. "update command room", said by the customer, stays the trigger: nothing applies itself.

**Approach (silent append, no calibration question, per the Phase 4.7 silent-add precedent and CONTRACT Rule 28's auto_apply default): the module does the edit, through the WRITE door (Access preamble rule 8).** It is a writer, one line into the customer's CLAUDE.md and one ledger row, so it runs beside the data under the customer's writer id, never as a hand edit in this chat and never imported into a shell. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.claude_md_nomd_rule_v1:claude_md_nomd_rule_v1"}'
```

What the ONE call does, and which the prose must not restate loosely:

1. It locates the `## Session Rules` heading in `[WORKSPACE_ROOT]/CLAUDE.md` and appends this bullet, the module's `RULE_LINE`, byte-identical to the template's, at the end of that section's bullet list, preserving every existing bullet exactly:

```markdown
- IMPORTANT: A document about my work that I will read or forward — a prep, memo, one-pager, recap or report — is a Word, PDF, spreadsheet or deck file in my Command Room folder, never a Markdown text file, because Markdown opened in Word shows raw markup instead of a document; Markdown is only for the working notes Command Room keeps for itself.
```

2. If the `## Session Rules` heading is missing (older or hand-edited installs): it appends a NEW `## Session Rules` section containing only this bullet at the end of the file, the same sanctioned Rule-6 exception the email, widget, research and document-routing rule migrations use (appending a whole new section cannot mangle existing structure: still surgical, still additive). It never creates the section anywhere but end-of-file and never rebuilds any other missing section.
3. It re-checks the marker phrase is present in the written file, then logs `workspace_migration_applied` with `migration_id: "claude_md_nomd_rule_v1"` (the module's constant), `target_file`, `from_version`, `to_version`, `actor: "command-room-update-bridge"`. A `ran: false` answer with `context.status` `already_present` or `adjudicated` means nothing was written and nothing is said: the idempotency shape.

**Do not edit CLAUDE.md by hand beside it and do not compose the applied row yourself:** one writer, one line, one row. `result["ok"]` false with `reason: writer_identity_required` is the door's refusal: say its `line` and stop; the rule is not applied on a seat that cannot name its writer.

**Surface ONE plain-English line in the update summary (no question, no confirm), only when `ran` is true:**

> *"New: a document about your work is always a Word, PDF, spreadsheet or deck file in your Command Room folder, never a Markdown text file."*

### Migration: `claude_md_notes_line_v1` (cr1#1580, owner ruling 1 of cr1#1579: a project's session notes are `SESSION_NOTES_<folder name>.md`; silent one-line rewrite through the write door)

**Trigger gate (apply-once):** the module's own `plan` answers `pending` only when the workspace CLAUDE.md carries exactly one `- Project notes:` line naming a session-notes file other than the ruled one (onboarding wrote the owner's first name into that file name from the old template) AND the ledger carries no applied or skipped row for this id. An owner who puts the old line back is respected.

**Approach (silent, no calibration question): the module does the edit, through the WRITE door,** under the customer's writer id, never as a hand edit in this chat. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.claude_md_notes_line_v1:claude_md_notes_line_v1"}'
```

It replaces that one line's text with the module's `RULED_LINE`, byte-identical to the template's (`- Project notes: [Project folder]/SESSION_NOTES_<folder name>.md`), keeps the line's own ending and every other byte of the file, re-reads the file, and logs one `workspace_migration_applied` row with `migration_id: "claude_md_notes_line_v1"`. A `ran: false` answer (`already_present`, `no_notes_line`, `several_notes_lines`, `adjudicated`) means nothing was written and nothing is said. Do not edit CLAUDE.md by hand beside it and do not compose the row yourself.

**Say nothing in the update summary:** the owner's notes files are not renamed or moved; the line only stops naming the old spelling.

### Migration: `connector_jobs_draft_v1` (cr1#1877 slice 0, owner rulings 150, 151a and 151c: each declared connector carried over as a draft job)

**Trigger gate:** none beyond the module itself. A declared row that already carries a `job` block is left alone, so on a seat that ran it before the module answers an empty `drafted` and writes nothing. When the Hub has a page database, first `get` `config/live_sources` with the artifact database tool (the same read Hub set-up makes) and pass the document as read, or null; pass the Hub address recorded in the folder, or null. Never read a connector here.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>", "live_sources": <config/live_sources as read, or null>, "hub_address": "<the recorded Hub address, or null>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.connector_jobs_draft_v1:connector_jobs_draft_v1"}'
```

Say its `summary_line` once when it is not empty. A draft changes nothing any run does: it only lets the Hub ask the owner to confirm each connector. Client seats keep their drafts until each client's own setup call.

### Migration: `connector_jobs_meetings_v1` (cr1#1877 slice 3a, decisions 152m and 152n: a seat whose tools hold a meetings connector keeps capturing)

**Trigger gate:** none beyond the module itself. Run it after `connector_jobs_draft_v1`, on every update, including a seat where that one already ran. Pass every tool id visible in THIS session under `tools`, exactly as for `connector_display_name_repin_v1` (never `[]`; with the key absent it writes nothing and says `no_tools`). Never read a connector here.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>", "tools": ["<each tool id visible in THIS session>"]}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.connector_jobs_meetings_v1:connector_jobs_meetings_v1"}'
```

It drafts a `meetings` row only when the record has none and the tools name one verified meetings provider on exactly one server; it never touches a meetings row that exists, and it never writes a missing or unreadable record (`entities_unreadable` or `connectors_unreadable`: say its `summary_line` once, as for a draft, and leave the rest for the next update). Say its `summary_line` once when it is not empty. A seat it cannot draft for gets no row: its meeting capture and every meetings skill keep the plain meeting-notes search they ran before; choosing that connector comes with a later update.

### Migration: `discuss_list_retired_v1` (cr1#552, the owner's ruling 2026-11-06, option A1: the retired discuss-later list is emptied on update, each open item becoming a note on its person or project, or a My Plate task)

**Trigger gate:** the module's own `plan` (`release_actions.discuss_list_retired_v1.plan`) answers `nothing_open` on the overwhelming majority of seats (the list has taken no new item since MLK1, 2026-07-21, and most seats drained it), `adjudicated` when the ledger already carries this id's applied row, and `pending` only where a `commitment_to_discuss` row is still open (`plate_helpers.open_discuss_items`: not resolved, not under a live mute, not already moved). "update command room", said by the customer, stays the trigger: nothing applies itself.

**Approach (auto_apply, the readiness-retirement precedent: the owner's ruling is the authority, so no per-item question). The module does the move, through the WRITE door (Access preamble rule 8),** under the customer's writer id, never as a hand-written event and never imported into a shell. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"detector_context": {"from_version": "<from_version>", "to_version": "<to_version>"}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.discuss_list_retired_v1:discuss_list_retired_v1"}'
```

What the ONE call does, and which the prose must not restate loosely:

1. For every open item that resolves to a person or a project (the same person-then-thread rule a re-routed orphan note uses, `orphan_note.resolve_note_target`), it appends ONE `note` on that person or project carrying the item's words and `source_event_seq` = the item's seq.
2. For every open item that resolves to nothing and whose words read as something to do, it mints ONE My Plate task through `commitment_state.create_personal_task`, owned by the workspace's primary user, carrying the same `source_event_seq` (due the day its words name, when that day is still ahead). An item with no words, a bare name, a note-to-self or a correction, or words naming a day already gone, is never a task: it is kept as a note on the person or project its words name, else on the owner's record (cr1#973, `read_item`).
3. The discuss row itself is never edited, closed by hand or deleted: the note or the task that points back at it is what marks it moved, and `open_discuss_items` reads that. Then ONE `workspace_migration_applied` row with `migration_id: "discuss_list_retired_v1"` (the module's constant) and the counts. A seat that cannot name its primary user moves the items that resolve to a person or project, leaves the rest open, logs no applied row, and says so; the next update tries them again.

**Do not move an item yourself and do not compose the applied row:** one writer, one pass, one row. `result["ok"]` false with `reason: writer_identity_required` is the door's refusal: say its `line` and stop.

**Surface ONE plain-English line in the update summary (no question, no confirm), only when `ran` is true: `result["context"]["summary_line"]`, verbatim** (built by `discuss_list_retired_v1.summary_line`; never count the items yourself). The shape, for a seat that had items:

> *"Your discuss-later list is retired: 2 items became notes on their people or projects and 1 item became a My Plate task."*

`ran: false` with `context.status` `nothing_open` or `adjudicated` means nothing was written and NOTHING is said: a line about a list the customer never used is noise about a feature they never saw.

### Migration: `connector_display_name_repin_v1` (DISC1 — point the declared connectors at the connections this session can see)

**Why it runs without asking.** A workspace that declared a mail backend before the connector ids changed is pinned to an id that no longer exists in the tool list. Discovery reads that correctly as drift, and on a SILENT scheduled fire the rule is skip-the-leg-and-flag — so every mail leg of every scheduled chat runs dark until the customer happens to open a chat and confirm. A workspace that declared NOTHING is worse off: undeclared, some connectors expose no send path at all. The write here is one row per category plus its audit events, and the old connection id is kept on the account binding as history, never dropped.

Run it on the full-update intent path, with the fire-time tool list in hand, through the WRITE door (IDENT1 I-7; Access preamble rule 8) — it is a writer, so it runs beside the data under the customer's writer id, never imported into a shell. Render with `workspace_access.py plan run_writer --json '…'` and paste what it prints:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"detector_context": {"tools": ["<each tool id visible in THIS session>"]}, "events_jsonl_path": "<WS>/_hq/data/events.jsonl", "workspace_root": "<WS>"}, "name": "release_actions.connector_display_name_repin_v1:connector_display_name_repin_v1"}'
```

The ONE call plans and, only when there is something to write, writes: each category through `connector_config.set_declared_backend` (the declared delegate path — never a raw `entities.json` edit) and the audit pair per category. **Do not call `apply_plan` by hand beside it** and do not compose a second event: one writer, one pair of events per category. `result["context"]["status"]` other than a write (`no_tools`, `nothing_to_do`) means SAY NOTHING — on a seat whose declared connections are all visible (a recorded alias counts, IDENT1 I-1), which is every seat that has already taken this migration, there is nothing to report. An envelope that comes back `writer_identity_required` is a stop: say its `line`, verbatim, and nothing else.

**A category the migration cannot re-pin says the module's own line and NOTHING else** — the matching entry of `result["context"]["report"]`, verbatim. Never tell the customer to go and run this again somewhere else, in another chat or on another computer: the 2026-09-22 update did exactly that, and the chat it pointed at was the one the customer was already in.

The rules the module enforces, and which the prose must not restate loosely:

- A category is re-pinned only when the declared connection is ABSENT from this session AND exactly ONE visible connection matches it by capability fingerprint AND that connection's id is a stable one. Two matches, or none, means no write and one line in `result["context"]["report"]`.
- An UNDECLARED category is declared only when exactly ONE visible connection fingerprints for it. **Two mail connectors and nobody has said which is the business one is the customer's question, not the machine's** — it stays undeclared.
- Identity is the capability fingerprint (which operations a connection exposes), never the spelling of its display name.

Then surface **at most ONE line**, built by the module, never composed here: `result["context"]["nudge_line"]` (empty string = say nothing). It names the products now being read, in the customer's words, and how to point them somewhere else. A re-pin of an already-declared category is silent by design: nothing changed from the customer's point of view except that it works again.

### Future migrations

Each new migration in `WORKSPACE_MIGRATIONS` follows the same shape: detect → calibration question (if needed) → surgical edit OR skill invocation → log event. The pattern is intentionally repeatable so future versions can add migrations without touching this skill's structure.

---

## Phase 4.6: Install the runtime cache

**Runs ONLY on the merged app.** Read `CR_ENV` (the environment name `env_detect` reports). If it is not `merged_cloud`, SKIP this whole phase silently — on every other seat the helpers and the workspace are already on one machine and there is nothing to install. Do not announce a skip.

**Why it exists.** On the merged app the helper scripts run in a cloud container and the workspace is mounted only on the customer's own computer. Neither can open the other's files. So Command Room installs a copy of its own runtime into the workspace and runs every substrate operation there, beside the data. `shared/WORKSPACE_ACCESS.md` is the contract; this phase is the install step.

### Step 1 — compare what is shipped with what is installed

```bash
python3 "${CLAUDE_PLUGIN_ROOT:?}/shared/scripts/workspace_access.py" expect
```

That prints `{plugin_version, manifest_sha, file_count}` for the plugin you are running. Then run the `discover` block in the device shell (Phase 1 already resolved the workspace) and read `runtime_present`, `runtime_version` and `manifest_sha` from its JSON.

- `runtime_present` is true AND `manifest_sha` matches `expect` → **nothing to do.** Say nothing; move on.
- Anything else → Step 2.

### Step 2 — build, commit, verify

```bash
python3 "${CLAUDE_PLUGIN_ROOT:?}/shared/scripts/workspace_access.py" install --out <scratch dir> --ws "<WS from discover>"
```

That builds ONE zip (every shared script, the data schemas, the plugin documents those scripts open, `plugin.json`, and a `manifest.json` carrying a sha256 per file) and prints the commit plan. Skill files are never shipped.

1. Commit the zip with `mcp__remote-devices__device_commit_files`, using the `stagedPath` and `devicePath` the plan printed.
2. Run what `workspace_access.py verify` prints, in the device shell. It unzips into a folder no earlier unzip has used (`<version>/` the first time; a re-run of the build already verified re-checks that folder), recomputes every sha in the manifest, and writes the `current.json` pointer **only on a full match**.

**No approval card.** The folder grant the customer already gave is the permission; a second card per version is friction without a boundary gain. The install writes plugin code and nothing else into one directory, and the manifest is what proves it.

### Step 3 — say one line, and record it

On success, one line, nothing more:

> *"Command Room's runtime [version] is installed in your workspace."*

On a verification mismatch, do NOT run any data verb afterwards — the runtime is not trusted, so nothing that reads or writes the workspace may run in this update. Say one line:

> *"Command Room couldn't confirm its runtime in your workspace, so it stopped there. Say `what's new in command room` again and it will retry."*

Either way, carry the outcome on the `plugin_update` event this update already writes (Phase 5), in its notes: `runtime: installed <version>` or `runtime: verify failed`. Never a second event, never a separate receipt.

---

## Phase 4.7: Scheduled chats, one line and nothing touched (cr1#970)

**The owner's ruling, 2026-11-09 (cr1#970): the update touches no scheduled chat.** Scheduled chats are created, changed, switched off and removed by exactly two skills: `enable-command-room-schedules` (*set up command room schedules*) and `cockpit-setup` (*set up my hub* / *rebuild my hub*). This skill makes no scheduler call of any kind, reads no list of scheduled tasks, declares no scheduled writer, and runs neither of those skills, silently or otherwise. The one sequence on top (cr1#1389, the owner's request of 2026-11-18): on `finish update`, once this skill has finished, the chat goes on to `rebuild my hub` as if the owner had said it next (the Finish update section below); nothing in this skill's own steps changes. Why: an update and a Hub rebuild started a minute apart both rewrote the same Hub tasks, two writers on one task set, which is how a task is lost, doubled or switched off under the other chat's feet.

The schedule work an update ships with (the previous version's chats removed, the retirement offers, the readiness retirement, the fold, the pauses a release item asks for) lives in `enable-command-room-schedules/references/schedule-changes.md`, and both owners run it every time they run. A scheduled chat registered as a stub composes its instructions from the installed plugin at every fire (cr1#638), so an update reaches it with no prompt rewritten; Maintenance is not a stub until cr1#972, so its prompt is refreshed by `set up command room schedules` or `rebuild my hub`.

### Intent-detection table

Determine intent from the trigger phrase that fired this skill:

| Triggering phrase | Intent | Phase 4.7 behavior |
|---|---|---|
| `update my command room`, `update command room`, `what's new`, `whats new`, `whats new in command room`, `check for updates`, `install latest`, `install the latest` | **full-update** | Say the one line below, when it is not empty. Touch nothing. |
| `set up command room schedules`, `set up my daily chats`, `enable schedules` | **schedule-only** | This skill is NOT invoked: those phrases belong to `enable-command-room-schedules`. |
| `finish update` | **full-update, then the Hub** | Say the one line below, when it is not empty. Touch nothing. The rebuild runs after this skill has finished (the Finish update section). |
| `set up my hub`, `rebuild my hub`, `update my hub` | **Hub** | This skill is NOT invoked: those phrases belong to `cockpit-setup`. |
| `configure my schedules`, `change my schedule`, `show my scheduled chats`, `list my schedules` | **schedule change / read** | This skill is NOT invoked: those phrases belong to `change-schedule` (the corpus row in `tests/triggers.yaml` agrees). `show my schedule` is the calendar's and no skill answers it. |

**The old dashboard phrases** (`install my dashboards`, `install dashboards`, `install missing dashboards`, `set up my dashboards`, `add my dashboards`, `i'm missing dashboards`) never reach this phase. The dispatch at the top of Phase 1 answers them first, with Phase 4's one sentence as the whole turn, and stops there: `bridge_plan(intent="artifact_only")` plans `run_phases: []` (Night M3, RETIRE1).

### The one line

On the full-update intent path, render ONE read through the door and paste what it prints:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"plugin_version": "<the installed version from the triple>", "tools": [<every tool id visible in THIS session, a deferred one by its name>], "workspace_root": "<WS>"}, "name": "schedule_handoff:pending_line"}'
```

Render that line with `workspace_access.py plan run_helper --json '…'` and paste what it prints, verbatim. It reads the activity log only and never the scheduler: is schedule work pending on this seat (a version since the seat's last applied schedule changes ships a schedule item, or schedule setup has never run here)? `result` is the line:

- Not empty: say it ONCE in the update summary, verbatim. It names `set up command room schedules` and `rebuild my hub`; never compose a schedule sentence of your own.
- Empty (no schedule work is pending, or this seat cannot set schedules up): say nothing about scheduled chats.
- An envelope that comes back `ok: false`: say nothing about scheduled chats.

Say nothing else about scheduled chats anywhere in this update: no count, no names, no proposal, no heads-up, no note that a chat is stale. The `plugin_update` row's `notes` carry nothing about schedules either.

### Migration: `workspace_shape_question` (v2.10.5)

Triggered when `_hq/data/entities.json` has no `workspace.shape` field at the top level. Asks the same one-line question that fresh onboarding's Phase 0c widget Q1 asks, stores the answer to drive per-shape defaults for future scheduled-task fires + briefing layout.

**Calibration question (verbatim from Step 0c):**

> *"Quick one — which best describes your work?"*
>
> ```
> 1. Operating business — you run one company
> 2. Holding company / multiple ventures — parent over operating units
> 3. Investor / fund — VC, PE, family office
> 4. Service business / agency — clients are the work
> 5. Nonprofit / mission-driven
> 6. Other
> ```
>
> *"Reply with the number, or describe it in a sentence."*

**Handling:**
- Accept the number (1-6) or free-text. If free text, parse to closest match; if ambiguous, route to `Other` and ask one follow-up: *"Got it — anything you want me to know about how you're set up?"*
- Apply via atomic-write per `shared/scripts/atomic_write.py`: load entities.json, set `data["workspace"]["shape"] = "operating_business" | "holding" | "fund" | "service_business" | "nonprofit" | "other"`, set `data["workspace"]["shape_note"] = "<free text>"` if Other, atomic-write back.
- Bump `version`, set `last_writer: "command-room-update-bridge"`, set `last_updated`.
- Log a `workspace_migration_applied` event with `migration_id: "workspace_shape_question"`.

**If the user declines** (says "skip" / "later" / "no"): log a `workspace_migration_skipped` event with `reason: "user_declined"`. The migration won't re-prompt unless explicitly invoked via `customize my workspace shape`.

---

### Migration: `org_tier_backfill_orgschema1` (ORGSCHEMA1 §2c — supersedes `org_reclassification_v2_10_3`; silent auto-apply per Rule 28)

Closes the untiered-org leak on EVERY install, not just pre-v2.10.3 upgraders. The old migration's `from_version < 2.10.3` gate meant it silently no-oped on current installs while post-onboarding paths kept creating untiered orgs — in the reference workspace all 21 org records had neither `tier` nor `relationship_type`. The gate is now keyed on the data, not the version, and the whole flow is a script so the gate is testable (`tests/run_orgschema1_test.py` pins it firing on a current install).

**Trigger gate:** fires whenever at least one org in `_hq/data/entities.json` is missing `tier` or still carries the legacy `view_exclude` key. Orgs with an explicit `tier` are never touched. Skip silently when no org qualifies. (No version check — the writer now defaults `tier`/`relationship_type` at creation, so this backfill converges to a no-op on healthy workspaces.)

**Silent auto-apply flow — run the script, do not hand-derive:**

```
python3 shared/scripts/backfill_org_tiers.py <workspace_root>          # dry-run, review counts
python3 shared/scripts/backfill_org_tiers.py <workspace_root> --apply
```

The script owns the whole contract: volume-tier inference per `references/ORG_AND_THREAD_MODEL.md` "Discovery" Stage 2 over the last 90 days of events.jsonl (zero-signal orgs land `external`, never `passive` — an automated pass must not make records invisible); `relationship_type` written only when unset (an explicit customer value is never overwritten); legacy `view_exclude`/`view_exclude_reason` migrated to `tier: passive` with the reason preserved into `notes`; atomic locked write with `version` bump + `last_writer`; one `tier_change` event per modified org with `triggered_by: "org_tier_backfill_orgschema1"`; one `workspace_migration_applied` event with `migration_id: "org_tier_backfill_orgschema1"` and `{orgs_examined, orgs_retiered, orgs_skipped}`.

**Customer-facing surface (one plain-English line, no question):**

> *"I refreshed how N companies in your workspace are grouped, based on your email patterns over the last 90 days. Want to look at any of them? Just ask me about the company."*

If `orgs_retiered == 0` (every org's current state matched inferred): surface a shorter line:

> *"All N companies in your workspace already look right — no changes needed."*

**Recovery path:** the auto-applied values stand; the customer can review or change any individual org by asking about the company (people-crm / workspace-manager flows). Never advertise a dedicated review command here — none exists, and a dead command is the most trust-destroying customer-facing bug class (guard G6).

**Atomic-write requirement:** per Phase 4.5 standard, entities.json mutations go through `shared/scripts/atomic_write.py atomic_write_json`.

**Why silent, not asked (v3.14.4+):** the previous confirm/edit/keep widget asked customers to think about taxonomy (vendor / prospect / service_provider / etc.) before they had any reason to care. Non-technical customers bounced off it. The inference is high-confidence enough to apply directly; the audit trail + recheck path are the safety net for the rare customer who wants to review.

---

## Phase 4.8: Play release-manifest remediations (v3.4.5+)

After workspace migrations apply, read per-version release manifests at `$PLUGIN_ROOT/shared/releases/v<X.Y.Z>.json` and play any whose detectors match the user's workspace state. This is where per-version remediations live — bug fixes that recover existing state, new-skill announcements, etc. Full schema and contract in `references/RELEASE_MANIFEST.md`.

**Why a manifest-driven layer:** plugin code updates fix forward but don't reach existing workspace state. A user upgrading v3.4.1 → v3.4.5 gets the new code (filter handles all commitment shapes, etc.) but: their previously-dropped commitments still need to be SURFACED on a re-fire; new skills like `process bug report` won't auto-discover themselves; future workspace-data backfills need a hook. Each release that introduces such a follow-up ships a manifest item describing it.

**The schedule release items this skill never runs (cr1#970, the owner's ruling 2026-11-09).** Skip `v600_instruct_schedules` as if its detector had answered `applies: False`: run no detector or action for it, write no row for it, and say nothing for it, never the item's text. It tells the owner to say `set up command room schedules`, and Phase 4.7's one line is the only sentence this update says about scheduled chats. Every earlier schedule item sits at or below the update floor (v5.33.2, cr1#1101), so the selector never offers it; the ones that acted on scheduled chats run in `enable-command-room-schedules/references/schedule-changes.md`, which `set up command room schedules` and `rebuild my hub` run every time. The list is `schedule_handoff.BRIDGE_SKIPPED_RELEASE_ITEMS`; never run an item on it here.

### Step 4.8a — Compute pending remediations

Determine `last_applied_version` from the most recent `plugin_update` event in events.jsonl. If none, fall back to the most recent `onboarding_checkpoint` event with `status: "complete"`. If neither, treat as `5.33.2`, the update floor (cr1#1101, the owner's ruling 2026-11-14). The selector below also starts from the floor when the version found is older, so no manifest at or below v5.33.2 ever plays.

**Select the pending manifests via the deterministic helper — do NOT compare versions by hand (v3.18.9+, "solid for all clients" hardening).** The selection is "every manifest with version `> last_applied AND <= current`, ascending". You MUST get this from `shared/scripts/release_remediation_selector.py`, NOT by string-filtering or string-sorting the filenames yourself. Version strings are NOT lexically ordered: `"3.10.0" < "3.9.1"` as strings, so a hand-rolled filter `v > "3.9.1"` silently drops every 3.10–3.18 manifest — a client on an old single-digit-minor version (the retired `commandroom2122–2177` installs) would miss every remediation across that range. The helper parses each version into a tuple of ints and compares tuples, which also handles 4-part versions (`3.13.8.1`) and any future double-digit minor/patch. Call it:

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 shared/scripts/release_remediation_selector.py shared/releases "<last_applied_version>" "<current_plugin_version>"
```

It prints a JSON array `[{"version", "path", "headline", "n_items"}, ...]` already filtered and sorted ascending. Iterate that list in order — never re-derive or re-sort it. (The command line raises any `last_applied_version` below v5.33.2 to the floor, so a legacy or unknown install starts at v5.33.2.)

For each manifest, for each item, run the detector via bash:

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 -c "
import sys, json, importlib
sys.path.insert(0, 'shared/scripts')
mod = importlib.import_module('release_detectors.<detector_module>')
fn = getattr(mod, '<detector_function>')
result = fn('${WORKSPACE}/_hq/data/events.jsonl')
print(json.dumps(result))
"
```

Skip items whose detector returns `{"applies": False}`. For items returning `{"applies": True, "context": {...}}`:

- **action: `announce_only` or `instruct_user`** — format the `prompt_template` with `.format(**detector_context)` and add to `pending_release_remediations` list.
- **action: `auto_apply` (v3.14.4+)** — invoke the action module's function via bash python (same plugin-root resolution as the detector), passing `(events_jsonl_path, workspace_root, detector_context)`. Handle the result per the auto_apply contract in Step 4.8b. See `references/RELEASE_MANIFEST.md` "Action contract" for the full schema.

**NO SCHEDULE LISTING RIDES IN THE DETECTOR CONTEXT (cr1#970).** This skill reads no list of scheduled tasks, so no item is handed `registered_ids` or `task_records`. The two items that read live schedule state are not run here at all (they are among the schedule release items skipped above). Never put a listing into the context, and never take one to fill it.

**THE VISIBLE TOOL IDS RIDE IN THE SAME CONTEXT (DISC1, MANDATORY).** The same rule, one fact over. A detector is handed one argument — the path to the events file (`references/RELEASE_MANIFEST.md`, "Item": `def fn(events_jsonl_path: str) -> dict`) — so a detector CANNOT see which connectors this session has. Nothing under `shared/scripts/` may enumerate them either. An action that resolves connectors therefore has exactly one supplier, this call site, and an action handed no tool list plans nothing by design. So merge the ids of every tool visible in THIS session into `$DETECTOR_CONTEXT_JSON` for every `auto_apply` item on this run, under the key `"tools"`:

```
DETECTOR_CONTEXT_JSON = {**detector_context, "tools": [<every tool id visible in this session>]}
```

Plain ids are enough (`mcp__<connection>__<operation>`); the actions accept objects carrying `tool_id` as well. If you genuinely cannot enumerate them, pass the context WITHOUT the key — never `[]`: an empty list reads as "I looked, and this seat has no connectors at all", which would be a licence to conclude things. With the key absent, `connector_display_name_repin_v1` returns `status: "no_tools"`, writes nothing, and says why in its own report.

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 -c "
import sys, json, importlib
sys.path.insert(0, 'shared/scripts')
mod = importlib.import_module('release_actions.<action_module>')
fn = getattr(mod, '<action_function>')
result = fn('${WORKSPACE}/_hq/data/events.jsonl', '${WORKSPACE}', $DETECTOR_CONTEXT_JSON)
print(json.dumps(result))
"
```

- **action: `apply_workspace_migration` (MIGRATE2, 2026-09-02 — DORMANT: no shipped manifest carries it yet; this block executes only once a deliberate manifest item lands with the operator's go)** — a versioned migration of files the customer READS (the first behind it: the memory-section seed into every safe PROJECT_BRAIN.md). Run it through the runner, never by importing the migration directly — the runner IS the safety posture: it refuses a decoy root (`_archive` / `_demo-framework` in the path, or no `_hq/data/entities.json`), refuses when two workspace candidates tie at the shallowest depth (pass the full discovery list as `candidates` so it can see the tie — never pick one yourself), runs the migration's dry-run first, applies ONLY when the dry-run plans cleanly with zero blocking rows, and otherwise returns the blocking rows as a disclosure having seeded nothing. Contract: `references/RELEASE_MANIFEST.md` "Action types".

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 -c "
import sys, json
sys.path.insert(0, 'shared/scripts')
import bridge_migration_runner
result = bridge_migration_runner.run_apply_workspace_migration(<the manifest item as a dict>, '${WORKSPACE}', answers=None, manifest_version='<manifest version>')
print(json.dumps(result))
"
```

  Read `result["status"]` and do exactly one of:

  - `refused` — the workspace could not be trusted (decoy, unanchored, ambiguous). Say so in one plain line ("I couldn't tell which folder is your workspace, so I left your project files alone") and STOP this item. Nothing was written or logged. Do NOT retry with a hand-picked path.
  - `needs_answer` — the migration needs the customer's ONE decision before it seeds (today: whether the judgment section of the memory notes may hold candid notes about people, or process observations only — the operator's 2026-08-31 ruling made this a per-workspace onboarding question; a workspace that already carries the setting, such as the operator's own, is never asked). Ask `result["question"]["prompt"]` verbatim, as a plain chat question, then record the reply and re-invoke:

```bash
# >>> CR ACCESS PREAMBLE v6 (CONTRACT Rule 22; shared/WORKSPACE_ACCESS.md) >>>
# The substrate is on the customer's machine; this process may not be. Every
# read, helper and write goes through workspace_access ON the host that holds
# the data. Never open, copy or tar a workspace file into this session, and
# never write one from here.
#  1 RESOLVE, once per call. The four lines below name the plugin root, the
#    environment, and -- on a seat whose files are local -- the workspace. On a
#    merged seat resolve instead with `workspace_access.py discover`, hand the
#    block it prints to the device shell, and keep its answer: WS, RT, BRAIN,
#    MODE; and DEVICE = the entry in get_device_info's connectedFolders whose
#    last path segment is WS's basename -- export CR_DEVICE_WORKSPACE="$DEVICE"
#    before the first plan, so a saved document can name the folder the
#    customer opens. Put CR_DEVICE_NAME="<the device name get_device_info
#    reports, spelled as it reports it>" in front of that first plan, in the
#    same command, so each write names the computer it came from (plan keeps
#    it for the session). Then hand that answer to `workspace_access.py
#    discover --compare '<its JSON>'` in this shell: `runtime_lags: true` (the
#    runtime is absent, or its manifest_sha is not this plugin's -- the version
#    alone no longer changes between builds) is a STOP: run the update-bridge
#    install step once, resolve and compare again, and if it still lags say
#    `lags_line` and stop. There is no container fallback. When the install
#    step brought it current, say that step's one line once in this answer
#    ("Command Room's runtime <version> is installed in your workspace."),
#    after anything the task must show first, even when the owner only
#    asked a question: the folder is never updated silently (cr1#1558).
#  2 BRAIN. When BRAIN is not null, `plan read` it first -- one call.
#    CONTEXT, always, one call: `plan run_helper` with name
#    `context_loader:load_context` and args {"workspace_root": "<WS>",
#    "skill": "<this skill's folder name>"}. Follow every rule in its
#    `rules`; an answer a rule shaped says so in the rule's own plain words.
#    Asked about the owner's own records and nothing on file answers, say
#    "I do not have that." The owner's rules are read through this loader
#    only.
#  3 HELPERS. One verb is one call (150 s budget). Render the command ONLY with
#    `workspace_access.py plan run_helper --json '{"name":"<module:function>",
#    "args":{...}}'` and paste what it prints, verbatim -- INCLUDING the
#    variables in front of python3, which carry the writer identity and the
#    run mode to the host that holds the data. The reply is one JSON
#    envelope; ok:false is a stop, never a hand retry.
#  4 WRITES. Only `plan write` and `plan append_jsonl` -- never an append
#    redirect, an in-place edit, a heredoc into the workspace, or a python body
#    that opens a substrate file.
#  5 LEGACY / LOCAL. When this seat's files are on this filesystem -- an older
#    sandbox seat, or a Code session on the customer's own machine -- the same
#    verbs run in this shell, and the four lines below resolve it for them.
#  6 THE SURFACE IS THE WHOLE ANSWER. A step that could not run gets ONE
#    sentence with no file, script, path, variable, shell text or mechanism
#    in it -- "One step could not run here; what is below is complete." or
#    "... is partial." Never narrate a workaround, never say what you tried.
#  7 STAGING. A file this chat needs for itself -- a widget copy, a scratch
#    render -- lives in this session's own scratch, never under the
#    workspace. Nothing under `_hq/` is created, copied or removed by a
#    redirect, `cp`, `tee` or `rm`: a file is written by `plan write` and
#    removed by `plan remove`, and a removal is reported in the envelope's
#    own words -- removed, moved aside, or still there -- never as done.
#  8 WRITERS. A document, a receipt, a close or a re-pin is written by
#    `plan run_writer` naming a writer on its list -- never by importing a
#    writer in a shell. The door forwards who you are; a writer with no
#    identity on this seat refuses in one sentence, and that sentence is the
#    whole answer.
#  9 FOLDER. Three tiers, one wording here and in the block the customer
#    pastes into the account's Claude instructions (claude_instructions.py,
#    TIER_LINES). If the owner's computer is connected, work in the Command
#    Room folder; if it is not attached, ask for it by name before doing any
#    work. If the owner's computer is not connected, ask for the Command Room
#    folder to be attached from OneDrive or Google Drive before doing any
#    work. If neither is possible, answer as plain Claude and do not go
#    through Command Room. A scheduled chat asks nothing: it works in the
#    folder it was registered with, or stops in one sentence.
SESSION_DIR=$(echo "${CLAUDE_CODE_TMPDIR:-}" | sed "s|/tmp$||")
PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-$(ls -d "$SESSION_DIR"/mnt/.remote-plugins/plugin_*/shared/scripts/chat_output_renderer.py /root/.claude/plugins/synced/*/*/shared/scripts/chat_output_renderer.py 2>/dev/null | head -1 | sed 's|/shared/scripts/chat_output_renderer.py$||')}"
eval "$([ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" 2>/dev/null && python3 shared/scripts/env_detect.py --shell || echo CR_ENV=unknown)"; export CR_ENV CR_PLUGIN_ROOT CR_BRAIN_FILE CR_LOCAL_FS CR_CLOCK_TRUST
WORKSPACE=$(find "$SESSION_DIR/mnt" -maxdepth 5 \( -name "_archive" -o -name "_demo-framework" \) -prune -o -type d -name "_hq" -print 2>/dev/null | awk -F/ -v z=0 '{print NF, $z}' | sort -n | head -1 | cut -d" " -f2- | sed 's|/_hq$||'); [ "${CR_LOCAL_FS:-1}" = "1" ] && [ "${CR_ENV:-}" != "merged_cloud" ] || WORKSPACE=""
[ -n "$PLUGIN_ROOT" ] && cd "$PLUGIN_ROOT" || true
# <<< CR ACCESS PREAMBLE v6 <<<
python3 -c "
import sys, json
sys.path.insert(0, 'shared/scripts')
import bridge_migration_runner
answer = bridge_migration_runner.record_answer('${WORKSPACE}', <result['question']>, '<the customer reply, verbatim>')
if not answer['ok']:
    print(json.dumps(answer)); sys.exit(0)
result = bridge_migration_runner.run_apply_workspace_migration(<the manifest item as a dict>, '${WORKSPACE}', answers={answer['key']: answer['value']}, manifest_version='<manifest version>')
print(json.dumps(result))
"
```

    If `answer["ok"]` is false the reply did not parse — ask once more, offering the two options in plain words; never seed under a default the customer did not choose. The recorded answer is written to the workspace's settings BEFORE the first seed, so the first render already honours it.
  - `blocked` — surface `result["surface"]` as an instruct_user-style disclosure (it already carries the rows). Nothing was seeded; a blocked outcome is receipted. Do NOT mark applied — the next update re-evaluates.
  - `noop` — already applied. Silent; do NOT mark applied (same as auto_apply's ran=False).
  - `applied` — surface `result["surface"]` (the notice, the honest what-happens-next line, and the undo line) in the Step 4.8b block; mark applied. The receipt lands in the workspace's own records beside the migration's journal (`result["receipt_path"]`). **Undo path:** if the customer later asks to reverse it, run `result["undo_command"]` exactly as given (it is the migration's own rollback for THIS workspace — it restores every seeded file from its backup and refuses any file edited since); never compose a rollback by hand.
  - `failed` — the failure is receipted; say nothing to the customer (same posture as a failed auto_apply without a fallback).

**Idempotency — type-aware (v3.13.8.3+, Bug #73 fix; v3.14.4+ extends to auto_apply):** prior-seen items are filtered based on their `action` type:

- **`action: announce_only` items:** skip if the item's `id` already appears in `applied_remediation_ids` or `skipped_remediation_ids` in any prior `plugin_update` or `plugin_update_remediation` event. Fire-once idempotency — these are informational and don't need re-surfacing.
- **`action: instruct_user` items:** ignore prior-seen state and re-evaluate the detector. If the detector still returns `{"applies": True}` (pending state still exists — e.g., user never named their AI, never picked a workspace shape), re-surface the prompt this run. If the detector now returns `applies: False` (user took the action), it's already filtered out by the detector check above. The detector IS the idempotency check for instruct_user — that's what makes the contract honest: the bridge re-nudges until the action lands or the user explicitly declines.
- **`action: auto_apply` items (v3.14.4+):** rely on the underlying action's own idempotency (typically a `_already_ran` check inside the wrapped helper). On each bridge run: re-evaluate the detector; if applies=True, invoke the action; the action returns `ran=False` if it short-circuited (already-applied) — bridge skips surfacing and does NOT mark applied. If `ran=True`, surface the notice and mark applied. Customers never see a "we already did this" message because the action surfaces only on the first effective run.
- **`action: apply_workspace_migration` items (MIGRATE2):** the migration's own dry-run is the idempotency check — a second run reports `noop` (nothing planned) and surfaces nothing; a workspace still carrying a blocking row re-surfaces the disclosure until a human clears it. Mark applied only on `applied`.
- **User-declined items** (`reason: "user_declined_permanently"` in a prior `plugin_update_remediation` event with `decline_kind: "permanent"`): always skip regardless of action type. The user opted out; respect that. They can opt back in by saying `redo release remediations`.

v3.13.8.3 makes the contract state-aware: announce when there's nothing to do, re-nudge when there is (the fire-once regression this fixed is in references/HISTORY.md in the staging repo § Bug #73). v3.14.4 adds auto_apply on top — the system DOES the thing rather than nudging the customer to type a phrase.

### Step 4.8b — Surface to user

If `pending_release_remediations` is empty → silent, proceed to Phase 5.

If non-empty → surface as a single labeled block, plain English, no per-item interaction needed (the prompts themselves carry the action for the user — either announce-only or instruct-user):

> *"**Here's what's worth knowing since you last updated:**"*
>
> Then a numbered list — for each item, the headline of its manifest (deduplicate if multiple items share a manifest), then the formatted prompt indented under it.

Example for a v3.4.1 → v3.4.5 upgrade where the user has 47 dropped commitments:

```
Since v3.4.1 → v3.4.5, here's what's worth knowing:

1. v3.4.2 — Inbound bug-triage skill added.
   v3.4.2 added the `process bug report` skill — receiving-side counterpart of the
   outbound `report-bug`. Next time a customer or teammate forwards you a bug report,
   the operator-side triage flow picks it up from there (customers only ever use `report a bug`): it verifies the diagnosis against the codebase
   with file:line references, runs a same-class sweep for related broken sites, logs
   the bug, and surfaces a fix-scope recommendation. Drafts a voice-calibrated
   acknowledgment reply held in Gmail Drafts (never auto-sent).

2. v3.4.4 — Commitments filter, full shape coverage.
   v3.4.4 fixed a filter that was silently dropping commitments. Your workspace has 47
   open commitment events that should have been surfacing on your plate but weren't
   (breakdown by shape: {'flat-new': 6, 'legacy': 19, 'owner_person_id-variant': 7,
   'other': 15}). Say `show waiting` to see them now.

3. v3.4.5 — Release-manifest system — update command room now plays per-version remediations.
   [prompt body...]
```

No "y/n" follow-up needed. `action: announce_only` items are informational; `action: instruct_user` items tell the user exactly what to type or click (use sparingly — see Rule 28 + RELEASE_MANIFEST.md "Action types"); `action: auto_apply` items (v3.14.4+) show the customer a plain-English notice about something the system already did on their behalf. Default to `auto_apply` for anything the system can resolve without customer input.

**auto_apply per-item handling at surface time:**

For each `auto_apply` item whose detector returned `applies=True`:

1. Invoke the action_module.action_function per the bash pattern above.
2. If `success=True ran=True`: format `notice_template` with `.format(**merged_context)` where `merged_context = {**detector_context, **action_context}`. Add to surface list with action="auto_apply" label so the user sees it's something the system did.
3. If `success=True ran=False`: action was a no-op (already-applied). Do NOT add to surface list. Do NOT mark applied — the detector will handle re-evaluation next run.
4. If `success=False` AND result has `fallback_prompt` AND manifest item has `fallback_prompt_template`: format the fallback template and surface as if instruct_user. Log `release_action_failed_fallback` event with `{error, item_id}`.
5. If `success=False` with no fallback: log `release_action_failed` event silently with `{error, item_id}`. Do NOT surface anything to the customer — a failure they can't act on creates more friction than silent skip.

Sample surface block for an auto_apply item:

```
1. Your activity log: I quietly set aside 12 incomplete entries from old data (recent).
   Your real history is intact.
```

The "I [did the thing]" framing is the canonical voice for auto_apply notices — past tense, customer-visible outcome, plain English. No "type X to do Y" instructions.

### Step 4.8c — Log per-item events

**One receipt per act.** If an `auto_apply` action returned `context.receipt_written: true`, it has already written its own `plugin_update_remediation` for this item — carrying what it actually did (the batch id, the counts, the bar) and the `receipt_role` that makes it that item's one-shot marker. SKIP this step for that item: writing a second row of the same type and the same `item_id` puts the same act in the operator's log twice and gives the idempotency read two rows to choose between (CONTRACT Rule 36). Every other item still gets its row here.

**A run that COULD NOT LOOK leaves its own marker too (SCHEDVIEW1 5.3).** An action that reads live schedule state and was handed no readback returns `ran: false` with `receipt_written: true` and an `outcome` of `no_readback`. Treat it exactly like the zero-result case below — surface nothing — with one difference that matters later: the marker is written as a NOTE, so the item stays ARMED. Since cr1#970 the two schedule items are not run here; the schedule-changes step of the two owner skills runs them with a listing. Three states, three receipts, three sentences: a run that looked and acted, a run that looked and found nothing, and a run that could not look. Before this, the third wrote nothing at all and was indistinguishable in the ledger from an item that never ran.

**A zero-result run still leaves its marker (DOORS1 1.5).** `context.receipt_written: true` now arrives from runs that DID NOTHING as well as from runs that acted — a one-shot whose bar found no rows, a switch-off on a seat where the job was already off. Treat those identically: skip this step, surface nothing (the action returns `ran: false`), and let the marker be what `applied_remediation_ids` carries. The v5.30.0 update-day cleanup parked zero rows on the operator's seat and wrote nothing at all, so the ledger could not tell a truthful zero from a run that never happened; that is the hole this closes, and it closes only if the marker is not duplicated here.

**A retired maintenance job needs no prompt refresh from this skill (DOORS1 1.1; cr1#970).** The `v5310_retire_age_out_job` item switches the job off in the workspace's own config and returns `context.prompt_stanza_retired: true`. It re-registers nothing: nothing under `shared/scripts/` may reach a scheduled task, by battery guard, and this skill touches no scheduled chat. The stanza the old prompt typed (the `age-out ... --apply` command line) has been DELETED from the CLI, so a seat whose prompt still carries it gets an argparse error and never a fire. A registered prompt is compared and refreshed by `set up command room schedules` (its Step 1.C) and by `rebuild my hub` (the schedule-changes reference's step 6); Phase 4.7's one line is what points there when schedule work is pending.

**Items that ask for a pause (DOORS1 1.5; cr1#970).** An `auto_apply` action can never reach a live scheduled task, and neither can this skill. The one item that asks for pauses is skipped above; if any item ever names task ids to switch off here, switch off nothing and say nothing about it. The pause two-step lives in `enable-command-room-schedules/references/schedule-changes.md`, where the two owner skills apply it with a listing of their own.

For each remaining item that surfaced (applies=True and not previously seen), append ONE `plugin_update_remediation` row through the door — every item's row in the one call, rendered in the container and pasted (OMIT `id`/`seq`/`ts` — the door auto-stamps `seq` and `ts` inside the writer lock, `ts` in UTC; a hand-typed "now" was the F-15 naive-local-clock bug class, v4.5.2 R4):

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"action": "instruct_user", "detector_context": {"count": 47}, "item_id": "v344_refire_commitments", "manifest_version": "3.4.4"}, "source_skill": "command-room-update-bridge", "type": "plugin_update_remediation"}]}'
```

The row's shape: `type`, `source_skill`, and `data` = `{manifest_version, item_id, action, detector_context}` (the detector's own context, as it came back).

The item_id is what makes future re-runs idempotent **for `announce_only` items** — the next time `update command room` fires, `announce_only` items with matching `(manifest_version, item_id)` in events.jsonl are filtered out at Step 4.8a. **`instruct_user` items do NOT use prior-seen idempotency** (v3.13.8.3+, Bug #73 fix); they re-surface as long as their detector still returns `applies: True`. The `plugin_update_remediation` event is still written for `instruct_user` items so audit trails capture every surfacing, but it does not gate future surfacings — only the detector + permanent-decline check do.

### Failure handling

- **Manifest JSON malformed:** log `release_manifest_parse_failed` with `{version, error}`, skip that manifest only, continue with the next. Don't block other manifests on one broken one.
- **Detector module import fails:** log `release_detector_import_failed` with `{module, error}`, skip the item, continue.
- **Detector raises:** treat as `{"applies": False}`, log `release_detector_raised` with `{module, function, error}`, skip the item, continue.
- **Detector returns malformed result (missing "applies" key, etc.):** treat as `{"applies": False}`, log `release_detector_malformed_result`, skip.
- **Action module import fails (auto_apply, v3.14.4+):** log `release_action_import_failed` with `{module, error}`. Surface skipped silently OR fall back to instruct_user if `fallback_prompt_template` provided.
- **Action function raises (auto_apply, v3.14.4+):** caught by the action wrapper itself — should return `success=False error=<traceback>`. If the action wrapper itself crashes (not the wrapped logic), log `release_action_raised` and treat as silent skip.
- **Migration runner (apply_workspace_migration, MIGRATE2):** never raises — every failure comes back as `status: failed` with the failure already receipted by the runner (a bad item, an import that fails, a migration that raises). Silent skip for the customer. A `refused` status is NOT a failure and is never logged into the refused tree — say the one plain line above and stop.

The goal: a broken manifest, detector, or action never blocks the rest of the update flow. The user gets the items that worked; the broken ones land in the failure log for the maintainer.

---

## Phase 5: Log the update event

After installs, workspace migrations and release-manifest remediations complete (full or partial), append a single `plugin_update` row through the door — rendered in the container, pasted. The row is `type`, `source_skill` and `data`; OMIT `id`, `seq` and `ts` (the door stamps them — a hand-typed id or timestamp is the F-15 class):

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"data": {"actor": "command-room-update-bridge", "applied_migrations": ["prompt_restructuring_preference"], "applied_remediation_ids": ["v344_refire_commitments"], "failed_artifacts": [], "from_version": "<INSTALLED>", "installed_artifacts": [], "newest_manifest_version": "<NM>", "notes": "<runtime notes>", "plugin_json_version": "<PJ>", "schedules_handed_off": true, "skipped_migrations": [], "to_version": "<CURRENT>", "unshipped_tip": false, "workspace_stamp": "<the workspace stamp>"}, "source_skill": "command-room-update-bridge", "type": "plugin_update"}]}'
```

**Check the receipt saved, through the read door, never in the file (cr1#1759).** On a seat written from more than one computer the row can go to this computer's own activity log (`_hq/data/computers/<mark>/events.jsonl`), and the shared `_hq/data/events.jsonl` then shows a gap where it would be: a run that looked there once reported a saved receipt as lost. So:
1. When the append's answer carries `line`, say that `line` verbatim, once.
2. Look for THIS receipt through the read door, by the `seq` and `ts` the append answer stamped on it (`stamped[0]`) and its `to_version`: `plan run_helper` with `{"name": "bridge_versions:receipt_saved", "args": {"workspace_root": "<WS>", "to_version": "<CURRENT>"}}`, adding to `args` the `seq` and `ts` keys copied from `stamped[0]` exactly as the append answer gave them (never typed, never guessed). It reads every computer's log. Never judge by the newest receipt (another computer's older receipt can carry a higher number), and never read, grep or tail the shared activity log to look for the row.
3. When the append answered `ok: false`, or `saved` is false, say that the update record did not save (`saved` false carries that `line`) and do not call the update complete.
4. When this check's own door call answers `ok: false`, or `saved` is null (the log could not be read, or the append's answer carried no `seq` or `ts`), the record could not be checked: say "The update record could not be checked just now." (the answer's `line` when it has one), and neither call the update complete nor say it failed.

**`schedules_handed_off: true` rides on every `plugin_update` row this skill writes (cr1#970).** It records that this update did no schedule work, so `schedule_handoff.pending_line` never reads this row as schedule work applied through its version (`schedule_handoff.HANDED_OFF_KEY`).

**MANDATORY — the version fields come from the Phase 1 struct, verbatim (WALKFIX1 Item I).** Build them with `bridge_versions.receipt_version_fields(<the Phase 1 struct>)` and merge the result into the event's data. Every `plugin_update` receipt this run writes carries the SAME three named members, so a reader never has to infer which member a bare number came from — the ambiguity that made one run's two receipts read first as a downgrade and then as a no-op.

`installed_artifacts` and `failed_artifacts` are always `[]` since Night M3 (nothing is installed); they stay so a reader of older rows sees one shape. If migrations were skipped (user-declined or structural mismatch), list them in `skipped_migrations` with a brief reason inline. The `applied_remediation_ids` list carries every release-manifest item the user saw in Phase 4.8 (v3.4.5+). The next run of this skill does NOT re-prompt for migrations the user explicitly declined (unless they say `redo workspace migrations`).

**Release-manifest idempotency is type-aware (v3.13.8.3+, Bug #73 fix):**
- `announce_only` items in `applied_remediation_ids` → fire-once, not re-surfaced.
- `instruct_user` items in `applied_remediation_ids` → re-evaluated each run via their detector. If the detector still returns `applies: True`, re-surface; once the user takes the action and the detector returns `applies: False`, the item silently stops surfacing.
- Items with a prior `plugin_update_remediation` event carrying `decline_kind: "permanent"` → always skipped regardless of type.

---

## Phase 5.5: The account instructions block: saved on an update, shown on request (FILECARD1, cr1#611; cr1#1755)

**Two forms (owner ruling 2026-11-24, cr1#1755).** On an update, the full run and the up-to-date exit, this step runs its update form: steps 1, 2 and 3, then ONE nudge line, and never steps 4, 5 or 6 (no card, no copy box, no paste line, no row). The nudge line is said only when step 2's answer says the block is new to this seat (`same_block` false): *"Your Claude instructions block changed. Say `show workspace instructions` when you want to see it."* When `same_block` is true, nothing is said. The show door (`show workspace instructions`, `show my Claude instructions`) runs the show form: steps 1, 3, 4, 5 and 6, with step 2 skipped. Because the update never records a showing, the nudge repeats on each update until the owner has asked to see the block once.

The workspace rules file is the only carrier of the routing rules, and it drops out of merged-seat chats (cr1#517) and never loaded in one cloud setup. The one layer always loaded, whichever folder is open, is the account's own Claude instructions (Settings, the box for how Claude should respond). Clients do not use projects (owner ruling 2026-11-03), and the plugin cannot write into that box, so this step saves the block in the folder on an update and shows it to the customer to paste on request. The block is fences and routing only: no preferences, people, projects or persona. Its map is generated per seat from the skills installed on it, custom pack skills included.

1. Render the block in this chat's own shell (plugin code, never the workspace; `$PLUGIN_ROOT`, the plugin as installed beside this chat, never `$RT`, the staged runtime, which carries no `skills/` folder): `python3 "$PLUGIN_ROOT/shared/scripts/claude_instructions.py" --plugin-root "$PLUGIN_ROOT" --folder-name "<the folder's own name: the last segment of WS>" --json`. The answer carries `text`, `sha256`, `chars` and `map` (`full`, or `daily_dozen` when the box's cap says the full map does not fit; the cap is `claude_instructions.BOX_CAP`, recorded by the build, never the chat's guess).
2. Ask whether this seat has seen THIS block, through the read door: `plan run_helper` with `{"name": "claude_instructions:shown_status", "args": {"workspace_root": "<WS>", "sha256": "<sha256>"}}`. When the answer's `same_block` is true, this step prints nothing and ends here: a second update with the same block does not show it again. A different hash (new skills on the seat since) is a new block: the update form saves it and says the nudge line; the show form shows it.
3. Save it through the write door: `plan write` with `{"rel": "_hq/Claude_Instructions.txt", "data": "<text, verbatim>", "expected_mtime": null}` (the file's current mtime instead of null when it already exists, so the refresh is a compare-and-swap).
4. Card it first (CONTRACT Rule 3): write `text` to a file named `Claude_Instructions.txt` in this session's own scratch and call `SendUserFile` on that copy with `display: "render"`. Never a path on the customer's computer.
5. Then the block itself, in a copy box the customer can select whole:

```text
<text, verbatim>
```

   Under it, ONE plain line, no question: *"Paste the block above into Settings, into the box for how Claude should respond, so every chat on your account works this way. It is also saved in your Command Room folder; say `show my Claude instructions` any time to see it again."*
6. Record the showing, through the door: `plan append_jsonl` with `{"holder": "command-room-update-bridge", "rel": "_hq/data/events.jsonl", "rows": [{"type": "claude_instructions_shown", "source_skill": "command-room-update-bridge", "data": {"sha256": "<sha256>", "map": "<map>", "chars": <chars>, "rel": "_hq/Claude_Instructions.txt", "folder": "<folder name>", "actor": "command-room-update-bridge"}}]}` (`claude_instructions.shown_row` is that row's shape; `id`, `seq` and `ts` are the door's).

---

## Phase 6: Close (one line, no pitch)

After a successful update, end with one line:

> *"You're up to date. You're done."*

Nothing else is offered — the add-ons menu retired with the sidebar path.

---

## Finish update (cr1#1389)

**Trigger phrase:** `finish update`. The Hub shows the line "Command Room updated to vX. Press Finish update." with a Finish update link when the installed plugin is newer than the version its page was built from, and the Morning Brief carries the same line (`cockpit_helpers.update_notice`). The link opens a new chat with `finish update` typed in and not sent, so this runs only when the owner sends it; nothing runs from the page, the brief or a scheduled fire.

`level_up_lines.bridge_intent("finish update")` is the full-update intent. In order:

1. **The update.** Phase 1 to Phase 5.5 exactly as for `update command room`: the runtime cache, the workspace-file migrations, the release-manifest remediations and the release notes, Phase 4.7's read still runs (FS-01), but on a seat with a Hub its line is not said, because step 2 applies the schedule changes it would point at; on a seat with no Hub it is said as usual. **The up-to-date exit is not a stop here** (Phase 2 says so): nothing pending means the update part is done, and the chat goes straight to step 2. This skill's own steps still make no scheduler call (cr1#970). Skip Phase 6's closing line; step 3 is the close.
2. **The Hub.** Read `cockpit_helpers:hub_pointer` once through the door. When `found` is false this seat has no Hub, so there is nothing to rebuild; go to step 3. Otherwise the chat goes on to `rebuild my hub`, which `cockpit-setup` owns, exactly as that skill says, as if the owner had said it next. That rebuild republishes the page with the installed version (so the Hub's Finish update bar clears) and applies the release's schedule changes through `enable-command-room-schedules/references/schedule-changes.md`, the existing path.
3. **One line saying what was done**, and nothing else:
   - both steps done: *"Update finished: Command Room is on vX, and your Hub is rebuilt."*
   - no Hub on this seat: *"Update finished: Command Room is on vX."*
   - the update stopped on an error (a refused step, not the up-to-date exit): the update's own stop sentence, and the Hub is not rebuilt.
   - the rebuild fails partway: *"Update finished: Command Room is on vX, but your Hub was not rebuilt: <cockpit-setup's own sentence>."* The page keeps its old version, so the Hub's bar stays up and the owner can press Finish update again; a second run finds the update part up to date, so it goes straight to the rebuild, and repeats only what is still owed, because both steps are idempotent.

---

## Show my Claude instructions (any chat with the folder attached; FILECARD1, cr1#611)

**Trigger phrases:** `show workspace instructions`, `show my workspace instructions`, `show my Claude instructions`, `my Claude instructions`, `show me my Claude instructions` (the show-instructions intent of the dispatch in Phase 1). Near misses: `my profile` stays with workspace-manager's profile page, and `pull up my Claude instructions` is not a phrase here, because workspace-manager owns `pull up [name]`.

The dispatch answers `run_phases` `["5.5"]`: run Phase 5.5's steps 1, 3, 4, 5 and 6, with one difference: step 2 is skipped. The block is regenerated from the skills installed on this seat every time, so a customer who lost the update chat, or installed a pack since, gets the current block; the saved file is refreshed in place (the file's current mtime as `expected_mtime`) and a new row records the showing. Nothing else about the workspace changes; this door is not an update.

---

## What this skill does NOT do

- Does not run schema migrations. v2.7.9 doesn't introduce schema changes; if a future version does, that's a separate skill (`command-room-migrate`).
- Does not install, refresh or uninstall any dashboard. Older pinned ones (Command Atlas / Commitment Cockpit / Pay Attention To, the Workspace Map, Quick Commands) stay until the customer unpins them; Phase 4 says so once.
- Does not modify `entities.json`, `aliases.json`, or any user data file (people-crm and workspace-manager remain canonical owners).
- Does not modify skill files. Skill behavior updates flow automatically through Anthropic's plugin distribution — this skill only fills the gap for things distribution can't reach (workspace-folder file edits).
- Does not re-run onboarding. If the user wants a full reset, they say `restart onboarding` (different skill).
- Does not re-prompt for migrations the user explicitly declined. If they said "No" to prompt restructuring on first run, subsequent runs respect that choice unless they say `redo workspace migrations`.
- Does not run on every session start. Only fires on explicit user trigger.
- Does not create, change, switch off or remove a scheduled chat, read the list of scheduled tasks or declare the scheduled writer (cr1#970, the owner's ruling 2026-11-09): those belong to `enable-command-room-schedules` and `cockpit-setup` alone, and this skill starts neither; on `finish update` the chat says `rebuild my hub` only after this skill has finished (cr1#1389). Phase 4.7 says at most one line naming `set up command room schedules` and `rebuild my hub`.

---

## Edge cases

**No `events.jsonl` exists.** User is on a very old install that pre-dates the JSON substrate. Route them to `restart onboarding` instead — update-bridge can't help; they need a full re-run.

**Plugin version JSON is unreadable.** Treat `from_version` as `"unknown"` and proceed with the full update.

**CLAUDE.md exists but `## Preferences` heading is missing.** Pre-v2.4 workspaces may have a different structure. Skip the workspace-migration with `reason: "structural_mismatch"`. Tell the user: *"Your CLAUDE.md is missing the Preferences section — that's a bigger change than I can safely make on my own. Say `restart onboarding` if you want a clean rebuild, or skip this for now."* Don't try to recover automatically.

**User declined a workspace migration on a prior run.** The Phase 1 adjudication gate (`shared/scripts/migration_adjudication.py` — keyed on the migration id, never on marker phrases) sees the prior `workspace_migration_skipped` event and reports the id suppressed; the migration is removed from `pending_workspace_migrations` for this run. ANY skip reason suppresses except the documented deliberately-re-surface ones (`user_deferred`, `awaiting_manual_apply`, `structural_mismatch`, `structural_mismatch_manual_fallback`). The user can opt back in by saying `redo workspace migrations` (which re-runs the gate with `--ignore-skips` so skipped ids surface again and Phase 4.5 re-runs — skip events stay in the append-only log, never deleted).

**Workspace migration partially applied.** If a prior run logged `workspace_migration_applied` but the marker check fails (user manually edited or removed the line afterward), the adjudication gate keeps the id suppressed on normal runs — never silently re-apply; the user clearly modified something on purpose. The re-add path is `redo workspace migrations`: on that flow, an applied-event id whose marker is now absent re-prompts with an explicit confirm before re-adding (apply-once migrations stay excluded — a deliberate deletion there is final unless the user asks on the redo flow).

## Narration leak scan (CUT-C item 8 — MANDATORY on every composed line)

Widget bodies are scanned inside `widget_transport.render_and_persist`; the PROSE this skill composes around them is not, unless this step runs. Before posting any sentence you composed — an ack, a header, a summary, a pointer, a "why" line — run `validate_chat_output(<the text>)` from `chat_output_renderer.py` (`shared/scripts/`). It raises `LeakDetectedError` on a raw id (`person_NNN`, `project_NNN`, `org_NNN`, a `cmt_` / `bp_` / `pcand:` wire id), an event or field name, a file name or path, or a score. ABORT the post and rewrite the sentence with the entity's name (`narration_names.humanize(text, narration_names.name_index(<WORKSPACE>))` is the one substitution). NEVER catch the error and post anyway. Text relayed byte-exact from a driver or the transport is already scanned and is not re-composed.

## The activity log is append-only (MANDATORY — CONTRACT Rule 31)

This skill touches `_hq/data`. **The activity log is never rewritten by hand.**
`events.jsonl` and its yearly shards are only ever ADDED to, through the
writers (`event_gate.append_event` / `atomic_write.atomic_append_jsonl`). No
step here, and no turn this skill runs in, may edit, truncate, reorder, delete
lines from, back up and rewrite, or restore that file — and may never instruct
anyone else to.

- A duplicate or malformed line is **quarantined through the cleanup skill's
  existing path**, never deleted (`recover_corruption.py` for malformed lines,
  `seq_health.py --mark` for a duplicate entry number).
- Correcting writes this skill made means **appending a reversal through
  `brain_undo.undo_batch`** with the batch ref the run advertised — a receipt
  and a real `undo`. `undo` after a re-run means exactly that batch, or the
  words "nothing to reverse"; never an improvised drop, an invented supersede,
  or a hand-edited file.
- If you believe the file itself must change, **STOP and say so in plain
  words.** Do not do it, and do not offer to.

## Routing (full trigger corpus)

The complete trigger family and fences for this skill, relocated verbatim from the pre-v4.5.1 description (the routing metadata is budget-capped by the platform; routing correctness is enforced mechanically by tests/triggers.yaml). Everything below remains binding at fire time.

> The update ritual: applies any pending workspace-level migrations (CLAUDE.md preference additions, BUSINESS_CONTEXT additions) and release-manifest remediations. Dashboards live in chat now: the old dashboard-install phrases below still route here and hear that one sentence; nothing is installed. Idempotent — re-runs are safe. Triggers on 'install my dashboards', 'install dashboards', 'install missing dashboards', 'i'm missing dashboards', 'set up my dashboards', 'add my dashboards', 'update command room', 'update my command room', 'whats new in command room', "what's new in command room", 'install latest', 'install the latest', 'check for updates', 'redo workspace migrations' (clears prior skip events and re-runs the migration pass). DOES NOT fire on a bare what's-new greeting with no Command Room in the sentence (small talk — answer conversationally, never run a version check). DOES NOT fire on 'rebuild [artifact]' (refresh, not install), 'restart onboarding' (full re-run, separate skill).
