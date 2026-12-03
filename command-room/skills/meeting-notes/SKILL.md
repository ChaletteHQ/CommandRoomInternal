---
name: meeting-notes
surfaces: both
description: "Process meeting notes from Granola or pasted text into structured artifacts — decisions, action items, SESSION_NOTES + Master Tracker updates. Triggers: 'process meeting', 'process the last call', 'process the call', 'meeting notes', 'meeting notes from', 'analyze this call', 'debrief from', 'log the meeting', 'summarize the call', 'summarize the meeting', 'action items from the meeting', 'action items from the call'. Plus 'tune meeting-notes'. DOES NOT fire on 'follow up', 'draft follow-ups', 'close the loop' — those go to follow-up-ritual. DOES NOT fire on 'prep me for' — that goes to call-prep. DOES NOT fire on a whole-day bulk re-run — 're-process today's meetings', 'reprocess my meetings', 'reprocess todays meetings', 'regenerate past meetings', 'process today's meetings': one call at a time is this skill; Maintenance's meeting-capture step already captures the whole day on its own."
---

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## Skill Boundary (v2.1)

- **Use meeting-notes for:** structured logging after a meeting — extract, route to SESSION_NOTES, append to events.jsonl, update MASTER_TRACKER / DECISION_LOG / PEOPLE.
- **Use `follow-up-ritual` for:** the same meeting + drafted per-attendee follow-up emails ready to send. If user says "follow up on that call" / "close the loop" / "draft follow-ups", defer to follow-up-ritual — it invokes this skill internally for the logging step.
- **Use `call-prep` for:** before a meeting, not after. "Prep me for…" phrases never fire this skill.

If the user's phrasing is ambiguous ("process the call and send follow-ups"), call follow-up-ritual — it covers both.

---

# Meeting Notes Skill (v2.0)

## Personification Contract (v3.13.8.4+)

Before surfacing the post-processing acknowledgment, read `shared/PERSONIFICATION.md`. The chat acknowledgment after processing is FIRST PERSON, plain text (no backticks around the meeting name): "Got it, {first_name} — I've processed [Meeting Name]. {N} commitments captured, {M} decisions logged. Anything to add before I file it?" Never the third-person "{brain_name} processed…" shape — the AI speaks as itself.

**{N} and {M} come from the claim audit (Step 9 pre-render, v4.5.2), never from extraction intent.** The 2026-07 dogfood caught this exact ack claiming "3 decisions logged" with zero decision events on disk (F-46). Count the events after appending, then speak.

## Writer Contract

Before writing to any workspace file, read `shared/WORKSPACE_API.md`. All writes must follow the File Ownership Map, Write Protocol, and Append Format defined there. JSON sources live in `_hq/data/`; markdown views in `_hq/views/` are regenerated and must not be written directly. Violations go to `_hq/CONFLICTS.md`.

You are a **primary appender** for `_hq/data/events.jsonl` — every meeting you process becomes at least one event:

- One `meeting` event with the person binding, summary, transcript reference — built ONLY via `meeting_capture.build_meeting_event()` (Step 9a1; BUG-8244: this line was a promise with no step for two years — 16 writer sites improvised 4 incompatible attendee shapes and a client workspace shipped every one of its meeting events with no binding, which broke relationship cadence, person history, and commitment closing downstream). Canonical binding = top-level `person_ids[]` (resolved) + `data.attendees[]` (invitee emails verbatim) + `data.attendees_external[]` (unmatched names).
- One `decision` event per captured decision (Step 5b — **MANDATORY in both modes**, v4.5.2; same contract the scheduled past-meetings writer uses).
- One `commitment` event per captured action item. **Schema is non-negotiable — see `shared/COMMITMENT_SCHEMA.md` and Step 5e below for the exact shape.** v2.7.15+ uses the canonical `data` envelope; legacy flat shape is read-only. Extraction never creates hierarchies (SUB1): no captured event carries `data.parent_id` — compound promises pre-split into PEERS; sub-item decomposition is the user's verb (`add subitems`), never an extraction output.
- One `person_proposal` (or `person_update_proposal`) event per unknown name meaningfully involved (Step 5f, v4.5.2 — pending-review, never chat-only).
- One `meeting_processed` receipt per processing run (Step 9a, v4.5.2 — the canonical already-processed marker the detectors read).
- One `meeting_summary` per meeting (and one per teammate's note on it), and one `feedback_captured` per piece of feedback given, through `meeting_substance:record_meeting_substance` (Step 5j, cr1#1014, both modes).
- One `interaction` event per person (`channel: "meeting"`) if not already implicit.
- Optional `status_change` or `scope_change` events when the meeting shifts project state.

**Every event you emit carries** `primary_thread_id`, `related_thread_ids[]`, `cross_ref_reason`, and `classification_confidence` per `references/ORG_AND_THREAD_MODEL.md` (schema field names unchanged for stability; the concept is "project"). Meetings that touch multiple projects (a 1:1 that covers a deal AND a vendor issue) get one primary + N related — never forced into a single project.

You never write `_hq/data/aliases.json` or a person's `aliases` yourself. A new spelling for someone on file (a nickname, a new email form) goes through the write door: `plan run_writer` naming `people_writer:door_update_person` with `{"add_aliases": ["<the spelling>"], "alias_evidence": "<the line that tied it to them>", "person_id": "<their id>", "source_skill": "meeting-notes", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local: `add_person_aliases(workspace_root, [{"person_id": "<their id>", "alias": "<the spelling>"}], source_skill="meeting-notes", evidence="<the line>")`). A spelling that comes back in `aliases_held` (`held` in-shell) was not saved, and you write nothing else for it: `name_on_file` means it is another person's name and the writer has raised the one question; `conflict` gets one line in your summary. After your appends, the writer helper regenerates affected views (`DECISION_LOG.md`, `PEOPLE.md`, `MASTER_TRACKER.md`).

You **append** to `[Project]/SESSION_NOTES_<folder name>.md` as a human-readable narrative duplicate of the events you just persisted. Both must succeed: if the events.jsonl append fails, skip the markdown append and log a conflict.

You **do not write** to `entities.json` projects (that's workspace-manager) or people (that's people-crm). For a **new person**, the durable record is the `person_proposal` event (Step 5f) — a chat suggestion ("say add [name]") on its own is NOT capture; dismiss that chat and the proposal is stranded forever (F-46 P2b). For a **project state change**, surface a suggestion: "Sounds like Project Y is now blocked — want me to mark it that way?" Owner skills execute on the next turn.

**Canonicalize every person and project reference via `aliases.json` before persisting any event.** No raw Gmail names or Slack handles in events. **And render from the canonical record too (v4.6.1 S3 / F-50 P2b):** every name the user SEES — the chat card header, SESSION_NOTES Attendees line, the meeting event's title, the brief docx — uses the resolved record's `canonical_name`, never the transcript's ASR spelling ("Myra Samples" rendered for a correctly-resolved Mira Sample). Transcript spellings survive only in verbatim evidence quotes and in an open `person_proposal`'s as-heard `name`. Full rule: `shared/ENTITY_RESOLVE_PROTOCOL.md` § Display names.

Additionally, this skill implements `shared/PASSIVE_CAPTURE.md`. The Granola connector read when processing a transcript emits corresponding events per that contract's rules (meeting event + per-decision events + per-commitment events, all dedup'd via source_ref hash).

---

## Overview

This skill transforms meeting recordings, transcripts, or summaries into actionable intelligence. It classifies every call into one primary project + any related projects, routes notes accordingly, updates the Master Tracker with commitments and next actions, and surfaces business context — scope changes, timeline pressure, relationship shifts, risks, and opportunities.

Works for **any business owner** — scaling fast, running operations, managing teams, navigating client relationships, or juggling multiple projects (deals, advisory boards, operating companies, vendors).

### What It Does

1. **Pulls the meeting source** — transcript from the meeting-notes connector the owner set up (via `tool_discovery.meeting_notes_tool`, never one found by its name), or process pasted text
2. **Extracts structured data** — decisions, action items, attendees, financial info, scope changes
3. **Routes to primary project** — saves the narrative to `[WORKSPACE_ROOT]/[Project Folder Name]/SESSION_NOTES_<folder name>.md`: the folder's own name, exactly as spelled (e.g., `Northstar/SESSION_NOTES_Northstar.md`). Never ask for or use the owner's name. To get the file, render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "session_notes_file:notes_file", "args": {"workspace_root": "<WS>", "folder": "<the project folder>"}}'`, paste what it prints and run that, and write to the `path` it returns: the ruled name in a folder with no notes yet, or the older spelling a folder already holds, appended to as it is (`shared/WORKSPACE_API.md` § Session notes file). Never rename or merge a notes file. On `no_folder`, tell the owner the project has no folder yet and never create one.
4. **Updates Master Tracker** — records commitments, last touched, next action, deadline pressure
5. **Updates ref files** — new contacts → contacts.md, scope/budget changes → scope.md, etc.
6. **Applies business lens** — flags what matters for strategy/execution (risks, opportunities, timeline pressure, relationship dynamics)
7. **Asks follow-up questions** — pulls context to understand implications, not just filing notes

---

## First-Run Personalization (SPEC FRP1)

This skill adopts the First-Run Personalization Protocol (`shared/FIRST_RUN_PROTOCOL.md`). All
three decisions are **show-then-tune (STT)** — the meeting is processed first, then one-tap
changes are offered. Read config through `get_config` — never the raw file.

```python
# Run the Access preamble first (CONTRACT Rule 22 v6, the block in shared/WORKSPACE_ACCESS.md): it resolves $PLUGIN_ROOT, exports CR_ENV, and cds there.
import sys; sys.path.insert(0, "shared/scripts")  # valid because cwd == $PLUGIN_ROOT per the preamble above
from skill_config_writer import get_config, save_skill_config, wipe_skill_config, is_configured

DEFAULTS = {
    "commitment_capture": "silent",    # silent (auto-capture) | confirm_first
    "verbosity": "standard",           # standard | terse
    "new_person_handling": "surface",  # surface (suggest now) | batch_to_review
}
cfg = get_config(workspace_root, "meeting-notes", DEFAULTS)
```

`commitment_capture=silent` (default) auto-emits commitment events per Step 5e; `confirm_first`
surfaces them for a one-tap confirm before writing. `verbosity` sets SESSION_NOTES narrative depth.
`new_person_handling` controls the "I see a new person X — add to team?" suggestion: `surface` now
(default) vs `batch_to_review` (collect into the confirm queue the weekly staff meeting renders,
instead of interrupting). **`batch_to_pulse` is the legacy spelling of `batch_to_review`** — LIFECYCLE1
retired the Pulse chat but a config saved before it must keep working, so read the two as the same
value forever and write only the new one.

**Mode dispatch (4 modes):**

| Mode | Trigger | Behavior |
|---|---|---|
| **Detect** (default) | "process the call", "meeting notes" | process with `cfg`. On the FIRST fire only (`not is_configured(...)`): `save_skill_config(workspace_root, "meeting-notes", DEFAULTS)` BEFORE rendering, then append the first-run block. |
| **Show settings** | "show meeting-notes settings" | render current config in plain English; no processing. |
| **Tune** | "tune meeting-notes" | pre-filled re-questionnaire OR freeform (table below) → `save_skill_config(..., is_reconfigure=True)` → confirm. |
| **Reset** | "reset meeting-notes to defaults" | `plan run_writer` naming `skill_config_writer:reset_skill_config` with `{"skill_name": "meeting-notes", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local: `reset_skill_config(workspace_root, "meeting-notes")`); say its `line` → next fire is a first-fire again. |

**The first-run block (transport):** the three decisions ride as `fr1`/`fr2`/`fr3` items in a
"Make this yours" section at the BOTTOM of the Step 9 OPEN ITEMS widget (the documented fr-item
preselect exception — see `shared/CHAT_ACTION_WIDGET.md`). When Step 9 renders no widget this fire
(nothing open), use a 2–3 line FOOTER after the processing acknowledgment instead:

> *First time processing a meeting for you. I set 3 defaults: **I'll capture commitments
> automatically** · **keep notes at standard length** · **flag new people as I spot them**.
> Say "tune meeting notes" to change any, or just tell me ("confirm commitments before saving" /
> "keep notes terse").*

Tap/answer → apply-choices → `save_skill_config(..., is_reconfigure=True, origin="first_fire_override")`.
The block renders exactly once ever (`is_configured` gate).

**Freeform tune (natural language → config):**

| User says | Config change |
|---|---|
| "confirm commitments before saving" / "ask me first" | `commitment_capture = confirm_first` |
| "just capture commitments automatically" | `commitment_capture = silent` |
| "keep notes terse" / "shorter notes" | `verbosity = terse` |
| "full detail in my notes" | `verbosity = standard` |
| "batch new-person suggestions" / "stop interrupting about new people" | `new_person_handling = batch_to_review` |
| "surface new people as you find them" | `new_person_handling = surface` |

After applying: `save_skill_config(..., is_reconfigure=True)` + confirm in one line.

## Step 1: Get the Meeting Source

### Option A: Transcript Auto-Pull (Preferred)

Resolve the transcript source via `tool_discovery.meeting_notes_tool(workspace_root, tools, "get_transcript")` (cr1#1877 slice 3a): only the connector the owner set up for meeting notes, never one found by its name. With none set up the answer carries `query` (`meeting notes`) and no tool: use the meetings tool the host's plain `meeting notes` tool search loads, and when the answer's `ask_line` is set, say it once in chat, never inside a saved file, brief or note (cr1#1877 slice 3a, 155p); a refused job answers its own line and nothing else is tried. Never hardcode a connector's tool names.

If Gmail, Calendar, or Slack are connected:

1. Check your calendar for recent meetings around the time/context the user mentions
2. If a meeting is found, pull the transcript automatically via the discovered tool
3. Confirm the meeting matches the user's description

If no calendar connector is active, no transcript tool is discovered, or no meeting is found, move to Option B.

### Option B: Fallback to Pasted Text

If the user provides meeting notes, a transcript, or a summary:
- Accept paste from email, Slack, Granola link, or manual notes
- Parse as-is; don't require a specific format

### Clarifying Questions (if needed)

If the meeting source is ambiguous, ask:
- "Which meeting are you referring to? (date, attendees, company/project name)"
- "Do you have a transcript, an email thread, or should I check your calendar?"

---

## Step 2: Parse and Extract

From the meeting source, extract:

| Item | Purpose | Notes |
|------|---------|-------|
| **Attendees** | Track who was in the room | First/last names, roles if mentioned |
| **Key Decisions** | What was decided | Who decided, any dissent or caveats |
| **Action Items** | Who owns what by when | Owner, deadline, description |
| **Financial Info** | Budget, revenue, pricing, costs | Amounts, currency, scope of spend |
| **Scope Changes** | New work, reduced scope, additions | What changed from baseline |
| **Timeline Pressure** | Accelerated deadlines, delays | Impact on plan |
| **Relationship Dynamics** | Tensions, alignments, trust shifts | Internal or client-facing |
| **Risks & Opportunities** | What could go wrong or right | Business impact |

---

## Step 3: Classify Projects (Primary + Related)

Every meeting resolves to **exactly one primary project** plus zero or more **related projects**. This is not branching logic — it runs the same way for every call. A 1:1 that covered one topic has one primary and an empty related list; a call that touched a deal, a vendor issue, and a recruiting update has one primary and two related projects. No separate single-project vs multi-project path.

For the full resolution rules and confidence model, read `references/ORG_AND_THREAD_MODEL.md` and `shared/PASSIVE_CAPTURE.md` (Project Resolution section). The summary that matters here:

1. Scan the extracted content. For each distinct topic, run the resolution order: direct marker → alias match → people clustering → org clustering → weak signal → no signal.
2. Score each candidate project 0.0–1.0. The highest-scoring project becomes `primary_thread_id` (schema field name unchanged); the rest become `related_thread_ids[]`, each with a one-line `cross_ref_reason`.
3. The overall `classification_confidence` for the primary project goes on every event produced by this meeting.
4. Bands: `≥0.75` auto; `0.40–0.75` provisional (silently flagged for weekly review); `<0.40` low-confidence (queued to weekly review as an ambiguous classification).

**Do not interrupt the user to confirm classifications.** Silent capture is the default — the weekly classification review (in `insight-generator`) is where the user confirms or corrects batched calls. The only exception is a brand-new person or a brand-new org surfaced by this meeting; those are owner-skill concerns (`people-crm`, `workspace-manager`) and are handled via the suggestion mechanism in the Writer Contract, not as a classification prompt.

**Never let an active "go [project]" session override content-based classification.** The skill routes based on what the meeting was about, not which project the user happened to be in when they invoked this skill. If the user is in Project A and the call was primarily about Project B, the primary_thread_id is Project B. Project A may appear in related_thread_ids if it was discussed at all.

**Routing effect:** The full SESSION_NOTES narrative is appended to the primary project's `SESSION_NOTES_<folder name>.md`. Related projects receive a short cross-reference line in their own session notes — never a duplicate of the full narrative. events.jsonl carries the full event (with primary + related + confidence); the markdown views are regenerated from it.

---

## Step 4: Route to the Primary Project

The primary project from Step 3 owns the SESSION_NOTES narrative. Save the full entry to: `[WORKSPACE_ROOT]/[Project Folder Name]/SESSION_NOTES_<folder name>.md` (the `path` `session_notes_file:notes_file` returns, Step 3).

For each related project, append a short cross-reference line to its own `SESSION_NOTES_<folder name>.md` (ask `session_notes_file:notes_file` for that project's folder too):

```
## [Date] — Cross-ref from [Primary Project display_name]
Brief reason this project was touched: [cross_ref_reason]. Full notes live in [primary project path].
```

Only prompt the user for a destination when classification confidence is `<0.40` on the primary project AND no plausible fallback exists (genuinely unknown content, not a known project). In that case: "I'm not sure which project this call belongs to. Best guesses: [top 3]. Pick one, or I'll hold it for your weekly review." Everything above the low-confidence floor routes silently.

### SESSION_NOTES Format

> **Sync rule (v3.11.1+):** If you add, rename, or reorder any section in the template below, update [`skills/enable-command-room-schedules/references/orchestrator-past-meetings.md`](../enable-command-room-schedules/references/orchestrator-past-meetings.md) Phase 4 sections list **in the same commit**. Pre-v3.6.4 these drifted silently; the past-meetings orchestrator dropped any content from a section it didn't know about.

```markdown
# Session Notes

## Meeting: [Title/Context]
**Date:** YYYY-MM-DD | **Duration:** Xm | **Attendees:** [List]

### Decisions
- [Decision 1]: [Who, context, any caveats]
- [Decision 2]: ...

### Action Items
| Owner | Task | Deadline | Status |
|-------|------|----------|--------|
| [Name] | [Task] | [Date] | Pending |

### Financial
- [Item]: $[Amount] | [Scope/Note]
- Run total: $[X] (budget impact, if any)

### Scope Changes
- [What changed]: [From → To]
- Impact: [Business impact]

### Context & Follow-Up
- [Assumption or clarification needed]: [Why it matters]

### Business Lens
- **Risks:** [What could derail this]
- **Opportunities:** [What we could leverage]
- **Timeline:** [Pressure points]
- **Relationships:** [Key shifts or trust factors]
```

> For the full SESSION_NOTES template with detailed fields and examples, see references/meeting-notes-detail.md → "Full SESSION_NOTES Template"

---

## Step 5: Refresh the Master Tracker (via the regenerator — NEVER a hand edit)

**MASTER_TRACKER.md is a REGENERATED VIEW** (`render_master_tracker.py`
rebuilds it from the substrate; the Writer Contract at the top of this file
says so). **Never hand-write a column into it** — a hand-edited cell is
erased by the next regeneration. This step used to instruct exactly that
(BUG-8330 item 16: a "Relationship Status" column written here was clobbered
by every regen — a write into a view no reader could ever rely on).

What actually updates the tracker is the DATA this skill already writes:
the meeting event (Step 5d), commitments (Step 5e), decisions (Step 5b),
and SESSION_NOTES routing — the regenerator derives Last Touched / Next
Action / Commitments from those. After the data steps land, refresh the
view through the WRITE door (MNSTEPS1, cr1#550: the regeneration rewrites the view, so on a merged seat it runs only through `run_writer`):

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "name": "render_master_tracker:regenerate"}'
```

Paste what it prints and run that. On a seat whose files are local the same call runs in this shell, `render_master_tracker.regenerate("<WORKSPACE>")`, and answers the same counts. `ok` false means the tracker was not refreshed: add `tracker` to the closing's skipped steps (Step coverage, below Step 9d).

Relationship-quality observations (new / strong / fragile / warming /
cooling) belong in the PEOPLE layer, not a tracker column: record them as
person facts through `people-crm`'s write protocol (`record_person_fact` —
additive events the person-history view renders), where a reader actually
exists.

## Step 5b: Log Decisions (MANDATORY in both modes — via decision-log's write protocol, never a direct view write)

> **v4.5.2 (F-46 P1):** this step is part of the mandatory data layer, exactly like Step 5e commitments. Pre-v4.5.2 it was gated to deep mode while the Step 9 chat card still rendered "DECISIONS LOGGED" — the skill claimed 3 decisions and wrote zero events; decision-revisit, weekly insights, and the decision log were blind to them. A decision that renders in the chat card MUST exist as a `decision` event first.

For each decision extracted in Step 2, append a `decision` event through the `decision-log` skill's write protocol (locked writer + view regeneration — per the Writer Contract at the top of this file: DECISION_LOG.md is a regenerated view; writing it by hand is forbidden). Build the event via the shared builder so the shape matches the past-meetings writer's contract, then append via the gate:

```python
# After the Rule 22 preamble + cd "$PLUGIN_ROOT" (same pattern as Step 5e)
import sys; sys.path.insert(0, "shared/scripts")
from meeting_capture import build_decision_event
from thread_resolve import bind_event_thread
from event_gate import append_event

ev = build_decision_event(
    "<what was decided — one standalone factual sentence>",
    source_ref="granola:<meeting_id>",          # same source_ref as the parent meeting event
    source_skill="meeting-notes",
    primary_thread_id="<same as parent meeting event>",
    person_ids=["<canonical decider id>", "<others party to it>"],
    project_id="<project_NNN — decision-log v3.13.0 mandate, when resolvable>",
    evidence="<verbatim or near-verbatim transcript quote>",
    rationale="<why — alternatives considered, if stated>",
    made_by="<who made the call, or 'Team consensus'>",
    source_event_seq=<seq of the parent meeting event>,
    confidence=<attribution confidence 0.0-1.0>,   # below 0.75 the builder forces data.pending_review: true
)
# SPEC THREADBIND1 §0 ruling 1 — a FALLBACK, not a second store.
# "<same as parent meeting event>" above is step 1 of the evidence order
# (the meeting's own binding) done by hand; when the parent meeting was
# ITSELF unbound (primary_thread_id came through empty), this gives the
# resolver one more shot at the attendees' org before the decision ships
# unbound. A no-op (byte-identical `ev`) whenever primary_thread_id is
# already set — never overwrites a real binding.
ev = bind_event_thread(
    "<WORKSPACE>", ev,
    evidence={"meeting_id": "granola:<meeting_id>",
             "attendee_person_ids": ["<canonical decider id>",
                                     "<others party to it>"]})
append_event("<WORKSPACE>/_hq/data/events.jsonl", [ev], holder="meeting-notes.decisions")
```

The speaker-attribution ambiguity guard (Step 5e) applies to decisions identically: ambiguous decider → `pending_review: true`, never an auto-pick. The cross-meeting fusion guardrail applies too — a decision whose evidence phrase does not appear in THIS transcript is not written.

After the appends, regenerate the view via `render_decision_log.regenerate("<WORKSPACE>")` (decision-log's renderer invocation pattern — silent per CONTRACT Rule 4).

It rewrites the view, so it runs through the WRITE door (DECDOOR1; named here by MNSTEPS1, cr1#550):

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "name": "render_decision_log:regenerate"}'
```

Paste what it prints and run that; on a seat whose files are local the same call runs in this shell. `ok` false means the view was not refreshed: add `decision_log` to the closing's skipped steps (Step coverage, below Step 9d).

Each event carries the fields the old hand-written entry carried:

```markdown
### [Date] — [Decision Title]        <- rendered BY the view regeneration, shown here for content shape only
**Project:** [project name]
**Decision:** [what was decided]
**Rationale:** [why — from meeting context]
**Made by:** [who made the call, or "Team consensus" if unclear]
**Impact:** [what changes as a result]
**Status:** Active
**Tags:** [relevant categories]
```

If no decisions were made in the meeting, skip this step. Don't create empty entries.

## Step 5c: Update People Database

If `[WORKSPACE_ROOT]/_hq/PEOPLE.md` doesn't exist, create it with a header: `# People\n> Auto-created by meeting-notes\n`

For each attendee from Step 2, check `[WORKSPACE_ROOT]/_hq/PEOPLE.md`:

- **Duplicate check first:** Search PEOPLE.md for the person's name (check for common variations — first name only, full name, nickname, different spelling like Skyler/Sara). If a likely match exists, update that entry instead of creating a new one. If unsure, ask the user: "Is [meeting attendee name] the same person as [existing entry name]?"

- **If the person is new** (no match found in PEOPLE.md): Add a profile entry:
  ```markdown
  ### [Full Name]
  - **Company:** [if mentioned or inferred]
  - **Role:** [if mentioned]
  - **How We Know Them:** Met in [meeting context/project name] meeting on [date]
  - **Projects:** [project this meeting belongs to]
  - **Last Interaction:** [today's date] — [meeting topic]
  - **Key Notes:** [anything notable about them from the meeting]
  - **Contact:** [email if available from calendar invite]
  ```

- **If the person already exists**: Update their **Last Interaction** date and add any new context to **Key Notes**. Add the project to **Projects** if not already listed.

Only add people who were meaningfully involved in the meeting. Skip generic attendees (e.g., a notetaker or admin who didn't participate).

---

## Step 5e: Append Commitment Events (MANDATORY when action items exist)

For **every action item** captured in Step 2's Action Items table, append one `commitment` event to `_hq/data/events.jsonl`. This is the canonical-shape required by `shared/COMMITMENT_SCHEMA.md` — read that file once if you've never written commitment events before, then follow the recipe below for each item.

**⛔ ADMISSION GATE (CAPTUREFLOW 2026-08-01) — MANDATORY, and it is CODE now.** Do NOT hand-build the commitment dicts and append them yourself. Assemble each extracted item as a plain kwargs mapping (the field names in the canonical shape below) and hand the WHOLE list to `meeting_capture.route_meeting_captures` — the one admission helper this skill and the scheduled `past-meetings` orchestrator both call. It runs, in one place: the capture floor (owner + concrete deliverable + consequence), the cross-meeting fusion guardrail (evidence must be findable in the transcript you already loaded), and party-only relevance scoping (`capture_gate.classify_capture`). It hands back events that are ready to append.

Why this replaced the prose recipe: the floor below has been stated here since Stage D and nothing enforced it (a third of sampled meeting captures were discussed-only), the fusion guardrail was prose with no code (a capture whose evidence appears nowhere in its transcript was written unhindered), and `party-only` — the shipped default capture mode — had never been consulted on the meeting path at all, because no meeting writer called the gate. Prose contracts don't hold; code chokepoints do.

```python
import sys; sys.path.insert(0, "shared/scripts")  # cwd == $PLUGIN_ROOT
from meeting_capture import route_meeting_captures
from event_gate import append_event

routed = route_meeting_captures(
    items,                                  # [{title, kind, due|no_due, owner_id/owner_external,
                                            #   counterparty_id/counterparty_name, evidence,
                                            #   span, classification_confidence, …}, …]
    workspace_root="<WORKSPACE>",
    source_ref="granola:<meeting_id>",
    transcript_text=transcript,             # the text you ALREADY loaded — never re-fetch
    meeting_date="<YYYY-MM-DD>",
    org_id=<the meeting's resolved org id or None>,
    org_name=<the meeting's resolved org name or None>,
    primary_thread_id=<resolved or None>,
    recorded_by_user=<the meeting record's captured_by_me as True or False; None when you did not read it>,  # cr1#2196: False = a teammate recorded it, so its `Me:` lines are not the user's
    source_skill="meeting-notes",
    attendee_records=<the meeting's attendee list, or None>,  # ATTENDEE1
    now_iso="<this fire's UTC now, ISO>",
    meeting_person_ids=<the resolved attendee person ids you will stamp on the meeting event in Step 9a1, or None>,  # ATTRIB1-B A5
)
append_event("<WORKSPACE>/_hq/data/events.jsonl",
             routed["book"] + routed["review"] + routed["observed"],
             holder="meeting-notes.commitments")

for line in routed["receipt_lines"]:      # ATTENDEE1 — never optional
    print(line)
for line in routed["notice_lines"]:       # cr1#512: no speaker label said who spoke
    print(line)
# ATTRIB1-A — carry the declared transcript class onto the meeting event in Step 9a1:
#   build_meeting_event(..., transcript_class=routed["transcript_class"],
#                       working_session=routed["summary"]["working_session"])
```

**⛔ THE TRANSCRIPT IS CLASSIFIED FIRST, AND THE FLAG IS DERIVED — YOU DO NOT CHOOSE `pending_review` (ATTRIB1-A, 2026-09-02).** Before any row is built the helper declares what kind of transcript this is (`meeting_capture.transcript_class`): `named` (speaker tags carry names), `me_them` (your voice and one collapsed other voice — most real transcripts), `unlabelled` (no markers), or `dictation` (`Me:` is the only voice — you talking to nobody: a working session). The class rides every row as `data.attribution.transcript_class` and comes back as `routed["transcript_class"]` for the `meeting` event. Every row also carries `data.attribution` — `{transcript_class, owner_basis, counterparty_basis, span, turn}` — which is the EVIDENCE the review flag is derived from: `owner_basis` is `inferred` when you resolved an owner id (or the kind is self-owed by definition) and `unknown` when a promise names nobody you could resolve; `counterparty_basis` is `inferred` for a resolved id, `unknown` for a name with no record or a promise with nobody on the other end, `none` for a task. `span` is where the row's own words sit in the transcript (token offsets, located from `evidence` — or from `span` if you pass the verbatim quote) and `turn` is the marker that stretch sits under (`Me` / `Them` / a speaker name). What you owe at extraction is the FACTS, not the verdict: the ids or names you resolved, the verbatim `evidence` (and `span` when you have it), `attribution_ambiguous` / `attribution_unknown` when the guard below applies, and an honest `classification_confidence`. Never pass `pending_review` yourself — a caller that does gets the derived value anyway plus a `capture_contract_violation` note on the row.

The backend's audio-source labels are read the same way (cr1#512): `Microphone:` is your voice, like `Me:`, and `System audio:` or `System audio (handle):` is the other side, like `Them:`. A handle that matches exactly one attendee other than you reads as that attendee. When the transcript has no speaker labels that say who was speaking (class `unlabelled`), `routed["notice_lines"]` carries one line that says so, printed beside `receipt_lines`; it is empty otherwise.

**⛔ THE OWNER COMES FROM THE TURN MARKER, THE COUNTERPARTY FROM THE CALENDAR, AND WHEN NEITHER ANSWERS THE ROW ASKS ONE QUESTION (ATTRIB1-B, 2026-09-04).** You still pass the facts; the helper now reads them against the transcript and the roster. The marker decides the owner ONLY when the grammar agrees with it: "I'll send…" under `Me:` is the user's promise (`owner_basis: speaker`); "you'll send…" under `Me:` is the user telling the OTHER party what they will do (owner = the addressee, `inferred`); "I'll send…" under `Them:` on a two-party call is the other attendee's promise (`calendar`); a named speaker's own first-person line is theirs (`speaker`). Disagreement never yields `speaker`. The counterparty resolves down a ladder — the two-party calendar, then a name the turn OPENS with ("Bo, I'll send you…"), then the previous turn's named speaker, then the meeting's resolved people when exactly one is left — and only when every rung fails does the row carry ONE question, `attribution.question = {kind: who_is_you, options: [the other parties], default: the party a heard name spells, or null}`. Pass `meeting_person_ids` (the same ids you stamp on the meeting event in Step 9a1) so the last rung has something to read. **M RULING 2 (night 8, 2026-09-03): `scheduling` and `agenda` rows ask NOTHING.** They book silently with their `counterparty_basis` on the record and the calendar closer finishes them later; the ONE question in the product is the one below, on a `promise`, rendered on the meeting card at most three times. Three fences ride the same pass: the user is NEVER their own counterparty (a self-reference is stripped and the row says `self_counterparty_stripped: true` — EXTRACT1 dragger 4); the user's own item that fails ONLY the consequence test is an ASIDE and goes to `observed` (kept for prep, no question, no row — D11); and every non-commissive speech act the W34 census found — advice ("you should…"), a request nobody accepted ("can you send me…"), a conditional offer the other side declined, speech reported about a third party ("she said she'd…"), and dictation to a tool ("Claude, draft…") — is NAMED on the row as `data.speech_act` (EXTRACT1 dragger 2). It is a LABEL, not a verdict: the row's lane and its `floor_code` are whatever the shipped floor decided, and a row that CLEARS the floor is never labelled — a promise naming a person and a date is a promise whatever nouns it contains. **Quote verbatim, or label the paraphrase (EXTRACT1 dragger 3, D-C):** pass `span` / `evidence` as the transcript's own words; when you genuinely cannot quote, pass `evidence_kind: "paraphrase"` on the item — the fusion guardrail is then honestly `inert` on that row and the label rides it, instead of a false `refused`. A row whose words locate is stamped `evidence_kind: verbatim` for you. The summary carries the tallies: `n_questions`, `n_owner_changed`, `n_self_counterparty`, `n_asides`, `n_paraphrase`, `speech_acts`.

**A dictated working session writes no open item and asks no question.** When the class is `dictation`, every capture goes to the `observed` tier (kept, searchable, feeds prep) — no row on the book, no queue row, no question — and `routed["summary"]["working_session"]` is `True`, which you stamp on the `meeting` event (`working_session=True`). The one exception is the caution rail, which is older and stands: a capture carrying a due date or a money amount ALWAYS surfaces as open, working session or not. Say so in the chat card in one line ("Working session — N notes kept for prep, nothing opened."); never "0 commitments".

**⛔ PASS `attendee_records`, AND RENDER `receipt_lines` (ATTENDEE1).** Hand the helper the attendee list you ALREADY have from the transcript backend — whatever shape it came in: dicts with a name and an email, the connector's own participant block (`"A Name from Org <a@x>, B Name <b@y>"`), or plain strings. `attendee_evidence.normalize_attendee_records` takes all three and, critically, PRESERVES the name↔email pair; the persisted `meeting` event does not (it splits emails into `data.attendees` and names into `data.attendees_external`, two lists with no correspondence), so the pair reaches this helper only if you pass it here.

What it buys: a capture whose counterparty or owner resolved to nobody, but whose name exact-matches an attendee OF THIS MEETING carrying an email, gets that person created and its id filled in BEFORE the pending stamp is evaluated — so the capture routes clean instead of sitting in the queue asking a question the attendee list already answered. Nothing weaker qualifies: a name-only attendee match, a one-token label, a near spelling, or an attendee of a different meeting all fall through to the ordinary propose path unchanged. A name the user has set aside ("not a person") is NEVER auto-created — the ignore beats the evidence.

`routed["receipt_lines"]` is one line per person created, and rendering it is MANDATORY: it names who was added, what it was derived from, what it unblocked, and that `undo` reverses it. An auto-creation with no receipt is the CAPTUREFLOW silent-drop class inverted. `routed["summary"]["n_auto_created"]` is the count for the receipt event; `routed["auto_created"]` carries the ids if you need them.

Omitting `attendee_records` is legal and changes nothing: no records means no evidence, no writer is consulted, and every item routes exactly as it did before this existed.

- `book` — ordinary open commitments.
- `review` — written `pending_review`, so they land in the **needs-your-call** queue and never in the open book. TWO kinds arrive here: rows refused by the fusion guardrail (`data.fusion_unverified`, `data.fusion_status: refused`), and rows the capture floor gated (`data.floor_gated`, with the `FLOOR_*` reason as their `review_reason` AND its stable code as `data.floor_code`). Every row in every lane also carries `data.fusion_status` (`verified` / `refused` / `inert`) — the guardrail's verdict is written, not just computed.
- `observed` — kept on file (searchable, feeds prep) with no open item, no count, no row: third-party↔third-party items under party-only, and below-floor items someone else plainly owes.
- `skipped` — near-empty since M's 2026-08-01 ruling. Nothing below the floor comes here; what is left is the honest residue (an item the canonical builder refused to construct). Never narrate it.
- Omitting `transcript_text` leaves the fusion check AND the two transcript-reading floor checks below inert; the sentence-level floor and the relevance gate still run. Pass it.

**Two of the floor's conditions read the MEETING, not the sentence (FLOOR2, 2026-08-06).** They are `meeting_capture.transcript_floor_reason`, they run inside the same helper, and they exist because the V1 re-measure found both of these clearing every other condition:
- `FLOOR_DONE_IN_MEETING` — the action was performed ON the call ("just click that right now") and nothing survives it. It never fires on an item with a post-meeting surface: a due date, a money amount, or a send/share/schedule/follow-up verb means the deliverable outlives the call.
- `FLOOR_SUPERSEDED_IN_MEETING` — the same conversation took the offer back afterwards ("you don't need to — the shared export covers it"). The row carries `data.superseding_quote`, the retracting words verbatim from the same transcript, beside the original evidence.

Both route to `review` like any other floor verdict, never to a drop. Both are deliberately conservative — an uncertain case books rather than gates — so keep extracting normally and let the helper decide.

**M RULING 2026-08-01 — a below-floor capture is NEVER silently dropped.** It used to be. The review measured the floor against a hand-judged sample and found it as likely to be wrong as right when it refuses — it destroyed a real promise for every junk capture it stopped, and the destroyed side left nothing behind to find. So the floor now ROUTES rather than deletes: the item goes to the queue as a `floor_gated` row the user can confirm in one pass. You do not need to do anything differently at extraction — keep applying the floor as your own judgment about what to send — but do NOT drop an item yourself on the grounds that the gate would have dropped it. Hand the helper everything you extracted and let the one code path decide.

Everything below describes the SHAPE of an `items` entry and the classification you owe at extraction. It is input to the helper, not a second write path.

**Trigger conditions — the capture floor (Stage D 2026-07; enforced in code by `meeting_capture.capture_floor_reason`; all must hold):** the action item has (1) a **clear owner** (an identifiable named person), (2) a **clear deliverable** (a specific artifact or decision, not "circle back"), and (3) a **real consequence** (someone is waiting on it, a date depends on it, or dropping it costs something). Vague action items ("we should think about X", "let's revisit") DO NOT qualify. This is the rule that cut one live workspace's open set 71→33: below-floor items bury real promises. **What "does not qualify" means since the 2026-08-01 ruling: it does not reach the open BOOK.** It is not deleted — the helper routes it to the needs-your-call queue as a `floor_gated` row (or to the observed tier when someone else plainly owes it), so a wrong call by a heuristic costs the user one tap, not a lost promise. See `COMMITMENT_SCHEMA.md` § "Extraction triggers" for full guidance. **Suppression rules:** if `_hq/config/commitment-rules.md` exists, read it BEFORE writing and skip any item matching a `never-track` pattern the user has taught.

**Learned extraction hints (Phase 6 Loop 5).** If `_hq/data/extraction-hints.md` exists, read it BEFORE extracting: `from extraction_hints import load_extraction_hints` → the returned lines are few-shot exemplars from documented misses (items the CEO had to log by hand within 24h of a meeting, clustered and approved by insight-generator's Loop 5 pass). Use them as additional positive examples of what SHOULD be captured — they extend the baked-in guidance; they never override the capture floor or a `never-track` rule. Missing file → no change. This is how the extractor improves from its own documented failures.

**Classify `data.kind` at capture (Stage D — REQUIRED; the gate rejects a kind-less commitment on the strict path):**
- Counterparty determinable (someone else owes it, or the user owes it TO someone) → `kind: "promise"`.
- Self-owed with NO counterparty (the user owes it to nobody but themselves) → `kind: "task"` — tasks live on the triage surface, never enter CRU matching, and never render in commitment aging.
- Scheduling intent ("set up the call with X", "lock time with Y") → `kind: "scheduling"`.
- "Let's discuss X" / agenda items → NOT captured (MLK1, 2026-07-21: the discuss list is retired and NO capture path writes `commitment_to_discuss`; pre-MLK1 these wrote that type). A bare "let's discuss X" has no owner, no deliverable, and no consequence — it is below the capture floor by all three of its own conditions, so skip it silently. If the discussion intent IS a real commitment ("Sam will bring the pricing options to Friday's call"), it qualifies on its own terms as `kind: "promise"` / `"scheduling"` through the normal floor. Never write `kind: agenda` either — that label remains registered but unwritten.
- Genuinely ambiguous → `kind: "promise"` and leave the owner / counterparty fields honest (an unresolved id → the basis reads `unknown` and the helper flags it; surfaces for review, never auto-closed).

**pending_review is default-on for low-confidence attribution (v4.5.2 safety inversion — MANDATORY), and since ATTRIB1-A D4 (2026-09-02) it is DERIVED from the evidence in code.** CRU auto-resolution gates on `data.pending_review`, so absence of the flag is an assertion of high-confidence attribution — and that assertion is now made by `meeting_capture.derive_pending_review` from what the row carries, never by the extractor. The row is flagged when ANY of these hold, and under NO other condition:
- `attribution.owner_basis` is `unknown` — a promise whose owner you could not resolve to an id (every `attribution_ambiguous` / `attribution_unknown` case below lands here);
- the kind is `promise` and `attribution.counterparty_basis` is `unknown` — a counterparty named in the source that still resolves to no person record after the attendee-evidence pass above has run (that pass is the ONLY thing that may answer this condition, and only from a name+email attendee record of this same meeting — it fills in the id, it never waives the check), or a promise with nobody on the other end;
- the capture floor gated the row (`data.floor_code`) or the fusion guardrail refused it (`data.fusion_status: refused`);
- `classification_confidence` is below the surface floor (0.7 baked — `confidence.CONFIDENCE_SURFACE_MIN`; `confidence.surface_min` per workspace) — so pass the number you actually believe. This is the only confidence field: there is no `data.confidence`, and a sensitive category (firing / pricing / contract terms) is expressed the same way — a low `classification_confidence` on that row, not a hand-set flag.

What you owe is the honest inputs. An item whose owner you could not resolve and which you write with a made-up `owner_id` is the write defect now — the flag follows the fields.

**Due-date nudge (S2):** every captured commitment proposes a `due` (from meeting language or a sensible default the user can push) OR carries explicit `data.no_due: true`. Undated items surface in the weekly triage, not the aging view — target is < 30% undated.

**Resolve the owner to a person id BEFORE appending.** Use `aliases.json` to canonicalize (e.g., "Mira" → `person_011`). If the owner is the user themselves ("I'll send the deck"), use the user's canonical id — resolve it with `primary_user.resolve_primary_user`, never by looking for the entity with `is_primary_user: true` / `is_user: true` (SPEC USERKEY1/USERKEY2: those flags are the seam's flag fallback, behind every pointer spelling it reads including the canonical `workspace.user_id`, and are unset on most real workspaces). If you cannot resolve the owner to a person id, surface a one-line suggestion at the end of the meeting summary — but DO NOT skip the commitment; emit it with `owner_id: ""` **and an owner reference the floor can see**, so the commitment isn't lost. Since CAPTUREFLOW the admission gate's first condition is exactly this one, and it is CODE: an item carrying no owner reference of ANY kind is below the floor, so `route_meeting_captures` sends it to the needs-your-call queue as a `floor_gated` row instead of onto the book — recoverable, but a question the user now has to answer that they should not have had to. So always pass one of — `owner_external: "<the name as heard>"` when you heard a name you cannot resolve; `attribution_ambiguous: true` + `attribution_candidates: [...]` when two attendees share the speaker's first name (the guard below); `attribution_unknown: true` when the transcript names no owner at all. Any of the three clears the floor's owner test — the floor grades promise QUALITY, and WHICH human owns it is `gate_commitment_data`'s question, not its. An unresolvable owner is a review item, never a reason to lose the row; `owner_id: ""` on its own is what sends it to the queue instead of the book.

**Speaker-attribution ambiguity guard (v3.2.3+):** before locking in `owner_id` from an alias lookup, check the meeting's attendee list for first-name collisions. If the Granola-tagged speaker name's first name matches MULTIPLE attendees on this call (e.g. "Rio" with both Rio Lange AND Rio Sample present), do NOT auto-pick — emit the commitment with `owner_id: ""`, add `data.attribution_ambiguous: true`, and add `data.attribution_candidates: [person_id_1, person_id_2, ...]`. Then add an explicit line to the meeting summary:

> *"Heads up — couldn't tell which '[speaker name]' was speaking on this call. Both [Name 1] and [Name 2] were there. Want to confirm who owns the [N] action items that came from them?"*

(Render the correct singular/plural from N — "the 1 action item" / "the 3 action items" — never "item(s)".)

Same guard applies for `decision` events. The bug class this closes: Granola has trouble disambiguating same-first-name attendees, and silently pre-v3.2.3 the resolver picked one — usually the alphabetically-first match in `aliases.json`. Memorialized failure: Sam's Summit Company has two PMs (Rio Lange, Rio Sample); commitments by either one were attributed to the wrong person and the user had no signal that the attribution was uncertain. **Never auto-pick on ambiguous first-name attribution; surface for review.**

### Canonical commitment event shape

```json
{
  "ts": "<ISO 8601 — the moment the commitment was MADE, i.e., the meeting start time>",
  "type": "commitment",
  "source_skill": "meeting-notes",
  "primary_thread_id": "<same as the parent meeting event's primary_thread_id>",
  "related_thread_ids": [],
  "classification_confidence": <inherit from the parent meeting event>,
  "person_ids": ["<owner_id>", "<counterparty_id — MUST be present when determinable (Stage E receipts)>", "<other people involved>"],
  "data": {
    "owner_id": "person_NNN",
    "counterparty_id": "person_NNN — who the deliverable is owed TO (or who owes it to the user). MUST populate when determinable (Stage E, F5): this feeds the CRU candidacy gate directly; without it the matcher falls back to title tokens and misses real completions (Bug #103 class). Retires requester_id/requester_person_id for NEW writes — readers keep the alias chain forever.",
    "counterparty_name": "<free-text name — SHOULD set when the counterparty is named in the transcript but resolves to no person record; the matcher matches recipient names against it>",
    "title": "<short verb-phrase, lowercase verb start, no trailing period, ≤120 chars>",
    "kind": "promise" | "task" | "scheduling",
    "evidence": "<the VERBATIM sentence from the transcript in which the promise was made — REQUIRED on every meeting capture, copied exactly, never paraphrased and never re-typed from memory. Two gates read this field and nothing else: the fusion guardrail proves the capture belongs to THIS transcript by finding a 5+ word run of it in the source text (a paraphrase can fail that check and drop the row into needs-your-call), and BULKGUARD marks an evidence-less row WEAK so it can never be bulk-confirmed. A capture with no evidence is a capture nobody can check.>",
    "due": "YYYY-MM-DD",
    "status": "open" | "overdue",
    "source_event_seq": <seq of the parent meeting event>,
    "source_ref": "granola:<meeting_id>"
  }
}
```

**Status calculation at write time:**
- If `due` is set and the parsed date is before today (UTC) → `status: "overdue"`
- Otherwise → `status: "open"`

**Title format examples:**
- ✅ "send updated pricing deck to Mira"
- ✅ "decide on Q2 hiring budget"
- ✅ "introduce Sam to Bo at Acme"
- ❌ "Send the deck." (no leading verb lowercase + trailing period)
- ❌ "follow up" (no specific deliverable)
- ❌ "discuss pricing" (no concrete deliverable)

**Dedup safety:** If you've already processed this Granola transcript before, check that you're not double-emitting commitments. The canonical already-processed marker is the `meeting_processed` receipt — check `meeting_capture.already_processed(workspace_root, source_ref)` (v4.5.2; a bare `meeting` event with the same `source_ref` also counts, for pre-receipt history). Match on `(source_ref, title)` — if both already exist for a `type: commitment` event, skip the append. The `scan-for-commitments` skill enforces this same dedup; the two skills are interchangeable for the same source data.

**Surface a count after appending:** at the end of the meeting summary, line: "Logged N commitments (M you owe, K others owe)." — gives the user immediate confirmation that the extraction fired. **N comes from the Step 9a3 claim audit (disk read-back), never from the extraction list** — F-50 shipped a 7-claimed/6-written off-by-one because the surface counted intent.

---

## Step 5e-bis: Close commitments fulfilled by this meeting (v3.11.1 — REQUIRED; rewritten CUT-A 2026-09-06 under M ruling R-A)

Commitments accumulate as "open" in events.jsonl forever unless something explicitly closes them. This step asks ONE question of the meeting — "did this call show a promise already on the book was kept?" — and hands the answer to the policy pass. **You NEVER call `commitment_state.close_commitment` from this step, in either mode.** The v5.28.0 attended test (B1.1) watched this step, told to score and close by hand, recommend five closes on a call that never mentioned four of them; the writer's door now refuses a direct meeting-notes close on transcript evidence by name (`TranscriptCloseWithheldError`), so the only route is the one below.

**The switch (M ruling R-A, 2026-09-06).** Closing on transcript evidence ships OFF. With it off, the most this step may write is a review proposal on the row (`commitment_review_proposed` — the `needs your call` / staff-meeting confirm shape); nothing closes. With it on (M says `turn on closing on evidence`), the tightened POLICY1-B pass closes — only with the meeting's own start time on hand, only a row captured BEFORE that start, only on one verbatim turn that both says done and names the item — stamped `resolved_by: meeting-notes`, on a batch, one `undo` away. The pass reads the switch itself; this step does not branch on it.

**Procedure (run BEFORE emitting new commitments in Step 5e, so a "delivered today" item isn't immediately re-opened):**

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
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "args_file": "<your scratch>/cr_meeting_closes.json", "name": "commitment_policy_pass:apply_meeting_closes"}'
```

**The write door, with the transcript in a file (MNSTEPS1, cr1#550).** The pass appends review proposals (and closes, when the switch is on), so it is a writer and runs only through `run_writer`; before this it was an in-shell call to a writer on no door's list, and on a merged seat the step was skipped. A whole transcript does not survive a pasted command line (a long one has already failed with "Argument list too long"), so it travels the way the End of Day's transcript pass carries it: write ONE JSON object into THIS SESSION'S OWN scratch on the host that runs the door (never under the workspace), name it as `args_file` above, paste what the form prints and run that. The file holds `{"meeting_ref": "granola:<meeting_id>", "transcript_ts": "<THIS meeting start ts, offset-carrying or UTC, e.g. 2026-07-28T18:00:00-07:00>", "transcript_text": "<full transcript text for THIS meeting>", "attendee_person_ids": ["<resolved attendee person_id 1>", ...], "attendee_records": <this meeting's attendee list, or null when there is none>, "user_names": ["<the CEO's own canonical name>"], "source_skill": "meeting-notes"}`. The answer's `result` is the counts dict described below. On a seat whose files are local the same call runs in this shell, `apply_meeting_closes("<WORKSPACE>", meeting_ref=..., transcript_ts=..., transcript_text=..., attendee_person_ids=[...], attendee_records=<the attendee list, or None>, user_names=["<the CEO's own canonical name>"], source_skill="meeting-notes")`, and answers the same counts. `ok` false means this step did not run: add `closes` to the closing's skipped steps (Step coverage, below Step 9d), and never call the result complete.

- **`meeting_ref` is PROV1 — the TRANSCRIPT the close was read out of** (`granola:<meeting_id>`, the meeting's native id prefixed with its provider), carried onto every close and proposal the pass writes as `source_ref`; it is also the self-evidence fence (a row captured FROM this transcript is never closed by it). A close is never blocked for want of one — since SPEC PROVMINT1, an empty `meeting_ref` makes the writer mint `session:meeting-notes:<now>` marked `surface_minted`, a pointer at the act rather than at the transcript, and PROV1's bare marker is no longer reachable here. But on this path there is always a meeting, so there is never a reason to omit it: a minted ref on THIS rail is a real transcript pointer thrown away, and the coverage split shows it as exactly that.
- **`transcript_ts` is the MEETING's own start — the same value Step 8 stamps as the `meeting` event's `ts`. Never the processing clock.** "Now" is after every commitment, so a guessed value fences nothing and reads as if it did. Without it every close is refused by name (`NoTranscriptTs` on `close_refusals`) and only proposals write.
- **What the pass does per open commitment** (`cru_match` Path 3 scorer, `commitment_policy.decide`, then `apply_transcript_results` — the same function Phase 4.6 of the past-meetings orchestrator calls): HIGH-confidence completion language on a row an attendee owns → a CLOSE when the switch is on, a review proposal when it is off (`n_close_withheld` counts it either way); a corroborating match inside the chip band → ONE review proposal per (item, meeting); schedule-shift language → `commitment_updated`, never a resolution; below the bar → nothing. A parent with open sub-items is never closed (SUB1 D3); a `pending_review` target closes only through the transcript door and only when the switch is on. **A close lands only when the transcript is tight (cr1#882, the owner's ruling on cr1#751):** the CEO's own report names the other person, and `attendee_records` shows exactly the CEO and that person, the same test Step 5e-ter applies. Everything else becomes a proposal (`n_close_not_tight` counts it) that waits for the CEO and is withdrawn, never closed, at the timeout; without `attendee_records` nothing is tight.
- **Conservative by construction.** The user-trust cost of falsely closing a commitment is much higher than the cost of leaving one open for a day; that is why the refusals exist and why the switch ships off.
- **Silent.** Per CONTRACT Rule 24, do NOT narrate "auto-resolved N commitments" or "proposed N" in the meeting summary, and never print a count from `counts` in chat. The user sees a close on the next Commitments fire and a proposal under `needs your call`; the brief's CHANGED line narrates closes (with `undo`) and, while the switch is off, one line saying how many promises look kept.
- **Dedup.** The pass seeds `already_proposed` from disk (one open proposal per commitment) and `close_commitment` is idempotent over the resolved-id set, so a same-turn race and a re-run are both no-ops.
- **Re-run.** `process this meeting` on an already-processed meeting re-enters this step exactly as above — the CRU pass is a CLOSER, not a capture, and closing a row the call showed finished is right every time you notice it (CAPTUREONCE1 refuses new rows on a re-run, never closes and corrections). A whole-day re-run enters Phase 4.6 of the past-meetings orchestrator, which calls the same pass under the same switch.

Same shape rules as follow-up-ritual's Step "Surface Open Commitments" — the two skills call the same entry.

## Step 5e-ter: Close what the CEO said, IN THEIR OWN WORDS, that they finished (EXIT1 — REQUIRED)

A DIFFERENT question from 5e-bis, a different rail and a different switch. 5e-bis asks "did this call show somebody's promise was kept" — that is the transcript closer, it is OFF, and nothing here turns it on. This step asks only: **in the CEO's own turns, did they report finishing something already on their list?** "I sent Quinn the deck." "Done with the quarterly deck." "Paid Stone Supply." It reads `Me:` turns and the CEO's own named turns and NOTHING ELSE; a sentence in anybody else's mouth is dropped before it is graded. It exists because 197 of the 317 open items on the operator's book have nobody on the other end: no message, reply, meeting or payment can ever show them done, and the CEO's own word is the only evidence they will ever have.

Run it AFTER 5e-bis and BEFORE Step 5e, for the same reason 5e-bis runs first: an item the CEO said they finished must not be re-opened by this same fire's capture.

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
import sys, json; sys.path.insert(0, 'shared/scripts')
from exit_doors import apply_own_word_closes
print(json.dumps(apply_own_word_closes(
    '<WORKSPACE>',
    transcript_text='<full transcript text for THIS meeting or dictation>',
    source_ref='granola:<meeting_id>',      # the transcript this was read out of
    user_names=['<the CEO\\'s own canonical name>'],   # so a NAMED transcript counts their turns too
    attendee_records=<this meeting's attendee list, or None when there is none>,
    transcript_ts='<THIS meeting start ts, the same value passed to apply_meeting_closes>',   # None for a dictation
)))
"
```

- **You never call `commitment_state.close_commitment` from here either.** The writer refuses the own-word door to every caller but this pass, by name, and refuses it entirely while the CEO has said `turn off closing when I say it is done`.
- **A statement that matches nothing opens nothing.** "I sent Quinn the deck" with no matching item on the book is a REPORT, not a promise: it closes nothing and it captures nothing. Step 5e's own capture rules decide what gets opened, unchanged.
- **Two items matching equally well closes neither and asks nothing** (M's ruling 6 — one question per item, and these items have none).
  **The one exception (cr1#910, owner ruling of 2026-11-11):** when the sentence is a tight report of two items and the meeting's start is known, the item whose own words the sentence says in full closes and the other goes to the confirm list; if neither is clearly better, both go to the confirm list and nothing closes. The helper does it.
- **Silent, like 5e-bis** (CONTRACT Rule 24): print no count in the meeting summary. The close narrates itself once in the CHANGED feed ("Closed N items you said you had finished — say `undo` to put them back").
- **A transcript reads the meetings connector's dials first (cr1#751, cr1#756).** The helper does it: with the close dial off it closes nothing and proposes nothing (`dial_skip_reason` says why); with `close_mode: propose` every report goes to the confirm list; otherwise a report closes outright only when it is tight: it names the other person, and the attendee list shows exactly the CEO and that person. Everything else goes to the confirm list, including a report followed by any denial, doubt or retraction. When `proposal_line` comes back non-empty, say it verbatim as its own line after `receipt_line`; it offers nothing and asks nothing.
- **A dictated working session is exactly where this earns its keep.** Step 5e writes no open item from a dictation; this step still lists what the CEO said they finished in it for them to confirm. Those are not in tension: one is about opening, the other about closing.

---

## Step 5f: Person Proposals for Unknown Names (MANDATORY in both modes — v4.5.2, F-46 P2b)

For each person who was **meaningfully involved** in the meeting (spoke, made a decision, took or received an action item, or was surfaced as an intro/prospect target) and resolves to NO person record via `aliases.json` / entities, write the durable proposal event — the same contract the scheduled past-meetings writer runs (its Phase 4.5b). Pre-v4.5.2 this skill surfaced "say add [name]" in chat only; if the user dismissed that chat, the name was stranded unrecorded forever while past-meetings wrote `person_proposal` events for the identical situation. Two capture writers, one contract — the event IS the capture; the chat line is just the pointer.

**Run this AFTER Step 5e (ATTENDEE1).** The attendee-evidence pass there may already have created some of these people — from a name+email attendee record, which is stronger evidence than anything a proposal can carry — so a name that resolved to nobody before Step 5e may resolve to a real record after it. Re-resolve, then propose only what is still unknown; proposing a person the same fire just created is a question with a printed answer sitting next to it.

1. **Dedup first (people_writer contract, v3.2+):** call `people_writer.find_existing_person(workspace_root, name=..., email=..., aliases=...)`. On a match, emit a `person_update_proposal` referencing the existing `person_id` with the proposed delta — never a second new-person proposal.
2. **On a miss**, build + append the proposal:

```python
import sys; sys.path.insert(0, "shared/scripts")
from meeting_capture import build_person_proposal_event
from event_gate import append_event

ev = build_person_proposal_event(
    "<full name as heard>",
    source_ref="granola:<meeting_id>",
    source_kind="meetings",
    source_skill="meeting-notes",
    primary_thread_id="<same as parent meeting event>",
    inferred_role="<role if stated, else None>",
    inferred_org="<org if stated/inferable, else None>",
    evidence="<the transcript line that surfaced them>",
    review_reason="<one line: why this needs the user's call>",
    confidence=<0.0-1.0>,
    workspace_root="<WORKSPACE>",
)
append_event("<WORKSPACE>/_hq/data/events.jsonl", [ev], holder="meeting-notes.person_proposals")
```

`workspace_root` arms the builder's org gate (WG1-B D-B3): a "person" name that is actually a tracked org comes back as an `org_proposal` event instead — append it exactly the same way; the org rail adjudicates it. Never strip the parameter to force a person row.

Every proposal carries `data.pending_review: true` unconditionally (the builder enforces it) — proposals are adjudicated by the user's Add / Not-relevant click, and they re-surface in review surfaces until adjudicated instead of dying with the chat.

**Named humans ONLY (PID1 D5 — MANDATORY).** A person proposal is written only when the source carried a NAME. An unidentified speaker or attendee ("speaker 2", an address with no display name) NEVER becomes a person proposal — `build_person_proposal_event` raises on an empty name by design, and working around that raise is the exact defect this rule closes (the live nameless rows rendered as undecidable queue rows). Instead, write ONE annotation per unidentified attendee:

```python
from meeting_capture import build_unidentified_attendee_event

ev = build_unidentified_attendee_event(
    "granola:<meeting_id>",
    attendee_hint="<the source's own label — e.g. 'speaker 2'>",
    attendee_email="<address ONLY when the participant metadata literally carries it, else None>",
    primary_thread_id="<same as parent meeting event>",
    source_skill="meeting-notes",
)
append_event("<WORKSPACE>/_hq/data/events.jsonl", [ev], holder="meeting-notes.person_proposals")
```

Annotations are FULLY SILENT (§0-4 ruling): no chat line, no queue row. The Sunday identity-reconcile job joins them against calendar invitees and later mail on the same address, promoting into the identity queue only when a name appears.

**Attach what the source carries (PID1 D10 — the FS-19 upstream lever).** When Granola participant metadata, calendar invitees, or mail From-headers carry a LAST NAME or an ADDRESS for a person you are proposing, put them in the proposal (`name` = the fullest spelling observed; the address goes in `evidence`/`source_ref` text verbatim so the F-3 observed-email rules can attribute it). This is what turns future first-name rows into confident-matchable or auto-eligible ones — the parked first-name cooldown is NOT the mechanism (M ruling: it would hide a real new same-first-name person for ~60 days).

3. **Chat surface:** the `new_person_handling` config still governs whether the suggestion interrupts now (`surface`) or batches to the confirm queue (`batch_to_review`; legacy spelling `batch_to_pulse` reads the same) — but that setting governs the CHAT layer only. The event writes in both settings, in both processing modes. Skip generic attendees (notetaker, silent admin) — same "meaningfully involved" floor as Step 5c.

**This step never writes person records** — `person_proposal` / `person_update_proposal` events only; people-crm executes the create/update on adjudication via `people_writer` (apply-choices Step 3a).

**On a merged seat, this step runs through the doors (cr1#1005 part 5).** Nothing is imported into a shell here, and the proposals are never skipped for want of a door. The dedup is the read door's `people_writer:door_find_person`. Each proposal or annotation is built by the read door, then landed by the append door, which runs the same event gate:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"aliases": ["<each alias heard>"], "email": "<the address the source carries, or null>", "name": "<full name as heard>", "workspace_root": "<WS>"}, "name": "people_writer:door_find_person"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"confidence": <0.0-1.0>, "evidence": "<the transcript line that surfaced them>", "inferred_org": "<org if stated, else null>", "inferred_role": "<role if stated, else null>", "name": "<full name as heard>", "primary_thread_id": "<same as parent meeting event>", "review_reason": "<one line: why this needs the user call>", "source_kind": "meetings", "source_ref": "granola:<meeting_id>", "source_skill": "meeting-notes", "workspace_root": "<WS>"}, "name": "meeting_capture:build_person_proposal_event"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"attendee_email": "<only when the metadata carries it, else null>", "attendee_hint": "<the source own label, e.g. speaker 2>", "meeting_source_ref": "granola:<meeting_id>", "primary_thread_id": "<same as parent meeting event>", "source_skill": "meeting-notes"}, "name": "meeting_capture:build_unidentified_attendee_event"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "meeting-notes.person_proposals", "rel": "_hq/data/events.jsonl", "rows": [<each result above that is an event, in order>]}'
```

`door_find_person` answers `{ok: true, match}`: a `match` means a `person_update_proposal` for that id, never a new proposal; `match: null` means build the proposal. `{ok: false, reason: "ambiguous"}` lists the `candidates`: say so in the chat and write no proposal for that name. Run the builder only for the names that need it, and land every row this step built in ONE append.

---

## Step 5g: Entity signals — moves and facts about people/orgs ALREADY on file (SPEC HIST1 Part 2 — MANDATORY in both modes)

Step 5f covers UNKNOWN names; this step covers what the meeting revealed about entities the workspace already tracks — a promotion, a company move, a discrete fact ("prefers async updates", "they raised a Series A"). Without it, that history evaporates with the transcript (the same class of loss the reconcile protocol exists for).

After the Step 5b/5e/5f event writes land, run the entity-signal scan over the substrate (it reads the just-appended events — bounded, windowed, capped):

It appends proposals, so it runs through the WRITE door (MNSTEPS1, cr1#550):

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"source_skill": "meeting-notes", "workspace_root": "<WS>"}, "name": "entity_signal_detector:run_entity_signal_scan"}'
```

Paste what it prints and run that; on a seat whose files are local the same call runs in this shell, `run_entity_signal_scan("<WORKSPACE>", source_skill="meeting-notes")`. Structured facts (the second rule below) go through the same door:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"facts": [{"category": "<preference|contact|personal>", "fact": "<the atomic fact>", "source_ref": "<the structured field it came from>", "target_id": "<the resolved person or org id>"}], "source_skill": "meeting-notes", "workspace_root": "<WS>"}, "name": "entity_signal_detector:apply_structured_facts"}'
```

`ok` false on either call means this step did not run: add `entity_signals` to the closing's skipped steps (Step coverage, below Step 9d).

Rules (the D3/S2 tier law — the scan enforces them; do not work around it):
- **Prose-inferred signals are confirm-ONLY.** "Sounds like Mira got promoted" becomes a `person_update` / `entity_fact` proposal on the brain rail (staff meeting / confirm card) — NEVER a silent field write, NEVER an auto fact. The scan writes the proposals itself; do not also hand-write them.
- **Structured participant metadata may auto-note NON-identity facts.** When Granola/calendar/mail STRUCTURED fields (not transcript prose) carry an atomic `preference`/`contact`/`personal` fact about a RESOLVED entity, pass it to `entity_signal_detector.apply_structured_facts` — it batch-stamps for one-`undo`, dedups, demotes `role`/`company_news` to confirm (S2), and the morning brief's CHANGED line narrates the count with a standing `undo`. Surface the returned `undo_line` in your chat close-out when `n_auto_applied > 0`.
- **This step never creates people or orgs** (that's 5f/PID1) and never touches records — proposals and additive fact events only.

---

## Step 5h: Deal-Signal Proposals (PIPE1 Part 2 — MANDATORY in both modes, silent tier)

After the substrate writes above land (the detector reads what THIS run just appended), run the deal-signal detector scoped to the orgs this meeting touched, and propose through the Living Brain rails:

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
# org_ids = the orgs THIS meeting resolved to (the counterparty org(s),
# including one this run just created for a new prospect; never the CEO's own
# org). Scoping lives in the detector; do NOT hand-filter its return.
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"org_ids": ["<resolved org id>"], "workspace_root": "<WS>"}, "name": "deal_signal_detector:detect_deal_signals"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "args_file": "<your scratch>/cr_deal_candidates.json", "name": "deal_signal_detector:propose_candidates"}'
```

Two calls through the layer (MNSTEPS1, cr1#550): detection is a READ (`run_helper`) and its answer's `result` is the candidate list; proposing APPENDS, so it goes through the WRITE door with `{"candidates": <that result list, verbatim>}` written as JSON into THIS SESSION'S OWN scratch on the host that runs the door (never under the workspace) and named by `args_file`. An empty list skips the second call. Paste what each form prints and run that; on a seat whose files are local the same calls run in this shell, `detect_deal_signals("<WORKSPACE>", org_ids=[...])` then `propose_candidates("<WORKSPACE>", cands)`. `ok` false on either means this step did not run: add `deal_signals` to the closing's skipped steps (Step coverage, below Step 9d), and render no nudge line.

Rules (all load-bearing):

- **Never `run_deal_signal_job` from here** — its `pack_run` receipt belongs to the Sunday `deal-signals` maintenance job; a meeting fire minting one would falsely satisfy the job's due-ness and its validator.
- **Propose-and-confirm only.** `propose_candidates` goes through `brain_proposals.propose(tier="confirm")` — cooldown + open-dedup enforced inside; nothing here writes a deal field, creates a thread, or touches the org record. Confirmation happens on the brain confirm card / Staff Meeting → apply-choices → `deal_state`.
- **Chat surface (plain chat lines immediately AFTER the Step 9 four-section card — the card's RECAP → DECISIONS LOGGED → BRIEF → OPEN ITEMS contract is unchanged; never invent a card section):** for each candidate the detector returned, render its `nudge_line` VERBATIM — one line per candidate, cap NOTHING (Bug #92b: the detector owns inclusion; a surface dropping a candidate on its own judgment is the regression class). Zero candidates → zero lines, no filler. The nudge teaches the typed command; the queued proposal is the durable capture either way (same two-layer contract as Step 5f).
- Detector import fails / raises → skip the step, note it in `pack_run.data.errors[]` if this fire writes one, and add `deal_signals` to the closing's skipped steps so the owner is told in one plain line (MNSTEPS1, cr1#550; it used to be swallowed silently). Best-effort enrichment; meeting processing never blocks on it.
## Step 5i: Objective Review Harvest (SPEC OBJ1, DRAFT — meeting-bound objectives only)

Some standing objectives are bound to a recurring review meeting (the objectives skill's meeting path). When THIS transcript is such an objective's review forum, harvest the stated status — this is the ONE place transcripts feed objectives (the objectives skill never reads transcripts itself; no parallel scanner).

**Merged seat: this step has no door form yet (MNSTEPS1, cr1#550).** The blocks below run only in a shell whose files are local. On a merged seat do not import them into a shell; skip the step and add `objective_review` to the closing's skipped steps (Step coverage, below Step 9d), so the owner is told it did not run.

1. **Cheap gate first (one call, usually empty):**

```python
import sys; sys.path.insert(0, "shared/scripts")
import objective_state, objective_math
candidates = objective_math.forum_objectives(
    objective_state.list_open_objectives("<WORKSPACE>"),
    meeting_title="<this meeting's title>",
    attendee_person_ids=[<resolved attendee person_ids>])
```

Empty `candidates` (the overwhelmingly common case): this step is done — skip silently, zero overhead.

2. **For each candidate, judge from the transcript you already read:** was the objective actually discussed, and was a status STATED or clearly expressed (someone said where it stands)? The bar is topical discussion of the objective's statement/theme with an expressed state — an off-hand name-drop does not qualify. Map the expressed state to exactly one of `on_track | at_risk | off_track | blocked`. If discussed with no clear state, or not discussed at all: **write nothing** — the absence is real signal (the objectives drift math counts undiscussed forum sessions); never fabricate a status to fill the slot.

3. **On a qualifying discussion, record through the single writer (idempotent per meeting — a reprocess is a NO-OP):**

```python
objective_state.record_review("<WORKSPACE>", "<candidate thread_id>",
    status="<on_track|at_risk|off_track|blocked>",
    source_ref="granola:<meeting_id>",
    context="<one line, their words, what was said about where it stands>",
    meeting_title="<this meeting's title>",
    source_skill="meeting-notes")
```

Commitments made in that discussion are NOT this step's job — Step 5e already captures them (they land on the objective's anchor/linked threads via normal classification). Decisions likewise stay Step 5b's. This step writes `objective_review` events only, and the 9a3 claim audit counts them (`MEETING_WRITE_TYPES` includes `objective_review`).

**Chat surface:** on a harvest, one line in the processing summary — *"✓ Heard where [objective name] stands — [status in plain words]."* No harvest, no line.

---

## Step 5j: Store what was said (cr1#1014, both modes)

The promises and decisions above are not the whole meeting. This step keeps a summary of what was said, so a later ask ("what did we say about the launch on Tuesday's call?") has something to read, and records feedback as its own kind of entry.

1. **The summary.** From the transcript you already read, write what was said, by topic: for each topic one or two plain sentences on what was said and who said it, then a short overall summary, at most 400 words in all. Use names, never ids. Say what was said; do not judge it, and keep long quotes out (the transcript holds the exact words).
2. **Feedback.** Each piece of feedback someone gave about the owner's product, service or way of working is its own item: their words (at most 80), what it was about, and whether it was a `request`, a `complaint`, `praise` or `other`. A remark that is not feedback is not an item. No feedback, no items.
3. **A teammate's note.** When the meeting connector lists another person's notes of this same meeting (a teammate's capture of the same calendar event, which the capture fire folds as a duplicate rather than processing it as a second meeting), read it and store it as a second summary, with `notes_from: "teammate_notes"` and `notes_author` set to the teammate's name. The owner's own notes, when they are what you read instead of a transcript, are `notes_from: "owner_notes"`.
4. **Record it in one call.** Write `{"summary": {"source_ref": "<this meeting's source_ref>", "title": "<title>", "meeting_ts": "<start>", "summary": "<the summary>", "topics": [{"topic": "<topic>", "said": "<what was said>"}], "thread_id": "<the primary thread id, when Step 3 found one>", "related_thread_ids": [<Step 3's related thread ids>], "person_ids": [<resolved attendee person_ids>], "notes_from": "transcript"}, "feedback": [{"said": "<their words>", "about": "<what it was about>", "kind": "<request|complaint|praise|other>", "from_person_id": "<their person id, when resolved>", "from_name": "<their name>"}]}` as JSON into THIS SESSION'S OWN scratch, never under the workspace, then render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>"}, "args_file": "<your scratch>/cr_meeting_substance.json", "name": "meeting_substance:record_meeting_substance"}'`, paste what it prints and run that. A teammate's note is a second call with its own summary and no feedback items unless the note records some. On a seat whose files are local the same function runs in this shell.
5. **Read the answer.** `ok: false` names the item it refused, and nothing was written: fix that item and call again once. `skipped` lists what was already on file (a reprocessed meeting); that is not a failure.

The summary is for display (ruling C3). It never replaces the transcript, and nothing reads a promise or a decision from it.

**Chat surface:** none. This step adds no line to the processing summary.

---

## Step 5d: Update Team Profiles (if `_people/` exists)

If `[WORKSPACE_ROOT]/_people/_team-config.md` exists, check meeting attendees against the team roster:

1. **For each attendee who matches a roster entry:**
   - Append to their `_people/[name].md` Interaction Log: today's date, "meeting", one-line meeting summary, reference to session notes file
   - For each action item assigned to this person (from Step 2): add to their Active Commitments table with due date, source ("Meeting: [title] [date]"), status "Open"
   - If relationship dynamics were noted about this person in the Business Lens (Step 7): append a one-liner to their Working Style section — but only if it's CEO-relevant and substantive (not "was in the meeting")

2. **For attendees NOT on the roster but who were meaningfully involved:**
   - Do NOT auto-add. Instead, note at the end of the meeting summary: "💡 [Name] was in this meeting but isn't on your team roster. Say 'add [name] to my team' if you want to track them."
   - Only suggest this for people who spoke, made decisions, or took action items — not passive attendees.

3. **Check for commitment updates:**
   - If the meeting resolved or delivered a commitment that's already in a team member's profile (e.g., "Bowie presented the Aspen Project numbers"), update the status cell in the PERSON.md profile TABLE ONLY (a regenerated Tier-2 view) to "Delivered" with today's date — the canonical commitment is closed (or proposed for confirmation, while closing on evidence is off) by Step 5e-bis's `apply_meeting_closes` pass, never by a direct `close_commitment` call from here (CUT-A, M ruling R-A). **NEVER edit the commitment event's `data.status` in events.jsonl (F4)** — in-place status mutation is the forbidden write class; closure is a tombstone append only.

---

## Step 6: Update Ref Files as Needed

If the meeting revealed new information, update the appropriate ref files:

| File | Trigger | Update |
|------|---------|--------|
| `contacts.md` | New person mentioned | Add: name, role, company, email/phone if available |
| `scope.md` | Scope or scale changed | Document change: what was baseline, what's new, impact |
| `financials.md` | Budget, spend, or revenue mentioned | Add line item with date, amount, rationale |
| `risks.md` | Risk or blocker surfaced | Log risk: description, severity, mitigation |
| `timeline.md` | Deadline or schedule shifted | Update milestone, flag if accelerated or slipped |

Reference the SESSION_NOTES file in the update: `See [Project Name] SESSION_NOTES, [Date]`.

---

## Step 7: Business Lens — What Matters (deep mode only)

After processing, surface the **business lens**. Frame these for **any business owner**, not just consultants.

### Key areas to examine:

**Scope & Delivery** — Did scope creep? Is timeline still realistic? Who owns this?

**Financial Health** — Budget being consumed faster? Any new revenue or cost shifts? Visibility on P&L impact?

**Relationships & Trust** — How's the relationship (warming, cooling, stressed, strong)? Any misalignment or trust issues to address proactively?

**Risks & Execution** — What could derail this? Pressure to accelerate beyond capacity? Most likely failure mode?

**Opportunities** — Expand, cross-sell, or deepen? Could a shift unlock value? What's the play?

> For detailed business lens questions to ask the user, see references/meeting-notes-detail.md → "Business Lens Questions"

---

## Step 8: Ask 2-3 Follow-Up Questions (deep mode only)

After processing, ask the user 2-3 smart follow-up questions that pull context and surface implications. These should **not** be generic ("how did it go?"), but specific to what the meeting revealed.

### Examples (adapt to your business):

**If scope changed:**
- "Do you have the bandwidth to absorb this change, or do you need to negotiate timeline or resourcing?"

**If financial impact surfaced:**
- "At this burn rate, when do you recalculate your budget? Should we flag this for a repricing conversation?"

**If timeline accelerated:**
- "What was your original deadline plan? Is this new deadline still feasible without cutting quality or scope?"

**If relationship shifted:**
- "Is [person] expressing a genuine concern, or is there tension you need to surface directly?"

**If action items landed:**
- "Who's the single owner of the critical path item? Do they have the info and capacity to execute?"

---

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

## Gotchas & Failure Patterns

> For detailed analysis of 10 common failure patterns (risk, prevention, check), see references/meeting-notes-detail.md → "Gotchas Section"

**Quick checklist:**

1. Meeting notes filed but not acted on — Is Next Action dated and assigned?
2. Scope creep without financial adjustment — Does change have budget/timeline impact in Tracker?
3. Financial numbers not tracked — Can you trace every $ to a line item?
4. New contacts not recorded — Can you pull up a contact from 6 months ago?
5. Relationship shifts missed — Is relationship status updated after every meeting?
6. Action owner doesn't know they own it — Does owner have visibility?
7. Master Tracker becomes stale — Is timestamp recent?
8. Granola transcript incomplete — Does transcript span full meeting?
9. Follow-ups are generic — Are your questions actionable?
10. Attendees understood differently — Did everyone leave with same understanding?

---

## Brief Authoring Rules — forwardable-clean (v2.10.9+)

**The .docx brief is forwardable to other meeting attendees.** Treat it as such. The brief contains ONLY factual, third-person, shareable content:

- Attendees, date/time, duration
- Topics covered (factual recap, not editorializing)
- Decisions reached
- Action items with owner + deadline (factual record only — not "M needs to clarify with…" framing)

**Forbidden in the brief docx:**
- Internal asks ("M needs to think about…", "you should reach out to…", "your call on…")
- Follow-up email drafts of any kind, in any section, even labeled as drafts
- Clarifying questions or "needs your decision" framing
- Business Lens commentary (risks, opportunities, relationship dynamics — that's the Step 7 chat surface, not the brief)
- Per-attendee personalized notes that one attendee shouldn't see about another

**Required in the brief docx:**
- Footer is auto-applied by `brief_writer` as `Command Room` (centered, muted). No "Forwardable: yes" line is needed — the absence of internal asks IS the forwardability signal. (Pre-v2.14.32 the footer carried a self-attestation line; v2.14.32+ structurally enforces clean output, so the attestation became redundant.)

Anything that's M-facing only (clarifications, follow-up drafts, internal decisions) splits out of the brief and into the chat OPEN ITEMS section instead. The brief stays a clean shareable artifact; the open-items live in chat where M resolves them.

---

## Step 9 — Converged chat output (v2.10.9+ — four-section card, forwardable brief)

After all extraction + persistence steps complete, produce the chat surface as a four-section card: **RECAP → DECISIONS LOGGED → BRIEF link → OPEN ITEMS**. Same data shape used by the scheduled `cr-past-meetings` orchestrator — single chat-format contract for both on-demand `process meeting` and the 5pm scheduled sweep.


**Step 9a — Generate the .docx brief (v2.14.32+ — `brief_writer` flow).** Use `shared/scripts/brief_path.get_brief_path("past_meeting", slug, date)` to compute the absolute path under `_hq/meetings/`, then pipe structured section content as JSON to `shared/scripts/brief_writer.py` stdin (same flow as `orchestrator-past-meetings.md` Phase 4 step 7 — see that file for the canonical JSON shape and section list). `brief_writer` produces deterministic, polished output with a hard-coded `Command Room` footer; the pre-v2.14.32 docx-skill invocation pattern + `Forwardable: yes` footer line are dead. Brief content still follows the **Brief Authoring Rules** above — factual recap only, no internal asks, no follow-up drafts. Cache the absolute path.

- **NEVER hand-roll the brief** with the generic `anthropic-skills:docx` skill, `python-docx` directly, or docx-js. Those paths bypass every gate and ship a substandard or PII-leaking brief (the v3.20.0 failure mode) — and the Brief Authoring Rules above are enforced at the render chokepoint, so a hand-rolled brief is one where none of them ran.
- **NEVER create, render, copy, upload, or update the brief — or any part, derivative, or restatement of it ("the recap", "the decisions", "a summary") — through Claude Docs (the built-in docs / artifact page), Google Docs, Google Drive, or ANY other document/file connector** (Slides, Sheets, Notion, OneDrive, Dropbox: the ban is on the connector delivery path, not one vendor's API quirk). It fails twice at once: the connector path bypasses every gate above, AND a connector-created file lands at that connector's default location with no folder control — for a Google Doc, and for a parentless Drive upload of the canonical `.docx` itself, that is My Drive root, not `_hq/meetings/` (the 2026-07-24 root-drop incident). Not exceptions: "for mobile", "so I can share it with the attendees", "as a copy alongside the canonical file" — **nor a direct instruction**: "put the meeting notes in a Google Doc for the team" is a request this gate refuses, not an override. The brief is already forwardable by design — that is what the clean-output contract above buys; hand back its link and let the user forward the file itself.
- **A Claude Doc produced anyway is exported into the folder (DOCS1 D-2, 2026-09-24).** When the host's built-in docs skill made a page despite the document-routing rule, the page is not the deliverable and is not left as the only copy: discover the docs seam with `tool_discovery.discover_docs_tool(<the tool ids visible in THIS session>, "export")` — never a remembered tool id; `None` means no docs tools in this chat, say so in one line and stop — then call the discovered tool for that doc's ONE tab with `format: "docx"` (a doc with several tabs: `read` the doc first and take the tab that holds the document). Put the payload — `{"doc_ref": "<the doc's link>", "kind": "past_meeting", "title": "<the doc's title>", "content_base64": "<what the export returned>", "format": "docx", "workspace_root": "<WS>"}` — as JSON into THIS SESSION'S OWN scratch (never under the workspace; a document does not survive a pasted command line — the same carrier the prep's payload uses) and land it through the WRITE door: `plan run_writer` naming `deliverables:export_claude_doc` with `args_file` pointing at that file. Its answer names the file by `rel` and carries `opener_line` — print that verbatim — and `receipt_row`, which you append through `plan append_jsonl` to `_hq/data/events.jsonl` (ONE `deliverable_landed` row; `null` means the same doc was exported inside the window and the file was refreshed in place — append nothing). The doc itself stays where it is: the product never deletes what it did not make. The gates above still bind — an exported doc is a copy of what the composer already said, landed where the workspace can see it, not a second render.

**Step 9a1 — Append the canonical `meeting` event (BUG-8244, MANDATORY in both modes).** The Writer Contract has promised this event since v2.x; this is the step that writes it. Construct ONLY via the builder — never a hand-rolled dict (hand-rolled shapes are how a client workspace ended up with every meeting event unbound, and a weekly insight claiming weeks of no contact with people they meet daily):

```python
import sys; sys.path.insert(0, "shared/scripts")
from meeting_capture import build_meeting_event
from event_gate import append_event

ev = build_meeting_event(
    "<meeting title>",
    source_ref="granola:<meeting_id>",            # same spelling Step 9a2's receipt uses
    source_skill="meeting-notes",
    primary_thread_id="<resolved or None>",
    org_ids=["<resolved org ids>"],
    person_ids=["<every attendee resolved against entities.json>"],
    attendees=["<every invitee EMAIL from the calendar invite / transcript backend, verbatim>"],
    attendees_external=["<display names with no entities.json match>"],
    summary="<1-2 sentence factual summary>",
    meeting_type="<sales|internal_1_1|external|board|...>",
    duration_min=<minutes or omit>,
    ts="<meeting start ISO — backdate to meeting time, not processing time>",
    source_had_attendees=<True when the invite/transcript listed ANY participants>,
    transcript_class=routed["transcript_class"],                  # ATTRIB1-A — from Step 5e's return
    working_session=routed["summary"]["working_session"],         # True only for a dictated session
    calendar="<business|personal>",                               # cr1#1745, cr1#1775 — from WHICH calendar read found this meeting's event, the rule Maintenance applies in code (meeting_binding.READ_MARKS): the seat's business calendar connector → "business"; the owner's personal calendar → "personal". Found by neither, by both, or any doubt: leave the argument out (no draft is made; fail closed). Never guess it from the title or the attendees
    calendar_title="<the calendar event's own title, as the read gave it>",  # cr1#1921 — beside the descriptive title above, so the Hub's wrap-up finds this meeting; leave it out when it matches no calendar event
)
append_event("<WORKSPACE>/_hq/data/events.jsonl", [ev], holder="meeting-notes.meeting")
```

Binding rules: resolve every attendee you can (`person_ids`), carry every invitee email you saw (`data.attendees`) even when unresolved — identity-reconcile corroborates merges from them and the backfill repairs history with them. An empty binding is legal only when the source truly listed nobody; `source_had_attendees=True` with nothing resolved stamps `data.binding_missing` so the claim audit surfaces it. `calendar` (cr1#1745) is the calendar this meeting's event is on, `business` or `personal`, exactly as the calendar read named it; a follow-up is drafted only for a row that says `business`, so never guess it: when the meeting matches no calendar event, leave it out and no follow-up is drafted.

**Dedup is IN THE BUILDER now, not in your memory (CAPTUREONCE1, M's ruling R4).** Pass `workspace_root="<WORKSPACE>"` to `build_meeting_event` and it REFUSES to build a second `meeting` row for a source_ref that already carries a `meeting_processed` receipt — it raises rather than returning something appendable. The same argument arms the same refusal on `build_decision_event` and `build_meeting_commitment_event`, and the append chokepoint refuses the row anyway if a writer somehow gets past all three. This paragraph narrates the code; it is not the place the rule lives.

**A REFUSED APPEND WITH THE RECORD LINE STOPS THE RUN (cr1#1939, decision 158dz).** If any append this run makes answers `ok: false` with reason `people_record_unreadable` (the people record cannot be read, so who the rows are about cannot be checked), stop here: write no `meeting_processed` receipt (the append chokepoint refuses it in that state anyway), and tell the CEO, in one sentence, that the meeting was not saved because this folder's Command Room record could not be read, and that it is processed again once the record can be read. Never say anyone is off limits, and never suggest changing the off-limits list.

**Step 9a2 — Write the `meeting_processed` receipt (v4.5.2, MANDATORY — F-46 P2a).** After the brief lands (so `brief_path` is known), append one `meeting_processed` event — the same receipt the scheduled past-meetings writer emits, and the canonical already-processed marker its Phase 3 dedup and the no-prep detectors read. F-50 proved the bare `meeting` event held off double-capture by accident, not contract; the receipt is the contract. This is a substrate event, NOT a `pack_run` run-receipt (that plumbing is owned elsewhere — do not touch it here).

```python
import sys; sys.path.insert(0, "shared/scripts")
from meeting_capture import build_meeting_processed_event
from event_gate import append_event

ev = build_meeting_processed_event(
    "<granola meeting_id>",
    source_ref="granola:<meeting_id>",           # same spelling as the parent meeting event
    source_skill="meeting-notes",
    primary_thread_id="<same as parent meeting event>",
    extracted_count=<decisions + commitments + proposals written this run>,
    pending_review_count=<how many of those carry data.pending_review>,
    brief_path="<workspace-relative BRIEF_PATH from Step 9a>",
    title="<the parent meeting event's title>",  # cr1#2418: the Morning names the meeting by it
    capture_summary=routed,                      # the Step 5e route_meeting_captures return
    appended=written,                            # what the Step 5e append ACTUALLY returned
)
append_event("<WORKSPACE>/_hq/data/events.jsonl", [ev], holder="meeting-notes.receipt")
```

`capture_summary` is the ONLY place the admission gates' own numbers reach the substrate: it stamps `data.capture_counts` = `{n_book, n_review, n_observed, n_skipped, n_floor_gated, n_deduped, n_deduped_on_disk, n_fusion_inert, floor_reasons, skipped_reasons}`. Pass it every time. `n_floor_gated` is the share of `n_review` the capture floor routed (a SUBSET of it, never added to it), `n_deduped` counts twin captures of one act that FLOOR3's collapse pass folded into a surviving row (never written, so no other count moves), `n_deduped_on_disk` counts something DIFFERENT and is never added to it — rows the append chokepoint refused because that `(source_ref, title)` pair was already on the ledger (you do not compute this one and you do not pass it — hand the receipt builder what the append returned and it derives the number from the chokepoint's own refusals for this meeting; one number standing for both facts is what made the 2026-09-07 receipt readable as a licence to delete twelve real rows), `n_fusion_inert` counts written rows the fusion guardrail could not check at all — a fire with no transcript stamps `data.fusion_inert` on every row it writes, in every lane, so that the absence of a refusal stops reading as a pass — and `floor_reasons` says which `FLOOR_*` condition did the gating — together they are how anyone finds out whether the floor is tuned right, which is a question the substrate previously could not answer at all. Counts and reason tallies only — never a title, never its evidence. (The receipt's own `title`, the meeting's, is a different field: pass it, cr1#2418, or the Morning shows the meeting as "Untitled meeting".) Nothing here goes in the chat card: the gates' arithmetic is for the receipt, not for the user's morning.

**THE RECEIPT MAY NEVER CLAIM A NUMBER THE LEDGER DOES NOT CARRY (INTAKE1, MANDATORY).** Capture the append's OWN return value and hand it to the receipt as `appended=`:

```python
written = append_event("<WORKSPACE>/_hq/data/events.jsonl",
                       routed["book"] + routed["review"] + routed["observed"],
                       holder="meeting-notes.capture")
ev = build_meeting_processed_event(..., capture_summary=routed, appended=written)
```

**On a merged seat, Steps 9a1 and 9a2 run through the doors (cr1#1005).** Nothing is imported into a shell here. Each row is built by the read door, then landed by the append door, which runs the same event gate and chokepoint:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"calendar": "<business or personal: which calendar read found the event of this meeting (the business calendar connector, or the personal calendar), as Maintenance marks it in code; found by neither, by both, or any doubt: leave the key out>", "calendar_title": "<the title the calendar read gave the event of this meeting; leave the key out when it matches no calendar event>", "person_ids": ["<resolved attendee ids>"], "source_ref": "granola:<meeting_id>", "summary": "<1-2 sentence factual summary>", "title": "<meeting title>", "ts": "<meeting start ISO>", "workspace_root": "<WS>"}, "name": "meeting_capture:build_meeting_event"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "meeting-notes.meeting", "rel": "_hq/data/events.jsonl", "rows": [<the result above>]}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"appended": <the stamped rows the Step 5e append answered>, "brief_path": "<workspace-relative BRIEF_PATH>", "capture_summary": <the Step 5e route answer>, "meeting_id": "<granola meeting_id>", "source_ref": "granola:<meeting_id>", "title": "<the meeting event's title, as above>", "workspace_root": "<WS>"}, "name": "meeting_capture:build_meeting_processed_event"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan append_jsonl --json '{"holder": "meeting-notes.receipt", "rel": "_hq/data/events.jsonl", "rows": [<the result above>]}'
```

Every other argument of the two builders is passed the same way as in the blocks above. The append door's answer carries `stamped`, the rows that really landed; that is what `appended` takes. It also carries `capture_once`, the chokepoint's own count of rows it refused because they were already on the book; pass its `n_deduped_on_disk` to the receipt builder as `"n_deduped_on_disk"`, because the builder cannot read that count from another process. Land the receipt every time, so a second chat sees this meeting as processed and writes nothing new.

Before processing on a merged seat, ask the read door `meeting_capture:rerun_status` with this meeting's `source_ref`, and when it answers `rerun: true` take the re-run case above: write nothing but the receipt. Do not wait for a builder to refuse: through the door its own check can miss a receipt that is on the book. A payload too long for one line goes in this session's own scratch as `args_file`.

**A pasted note's `source_ref` is `meeting_capture.pasted_source_ref(<the pasted text>)`** (on a merged seat, the read door `meeting_capture:pasted_source_ref` with `{"text": ...}`): `pasted:` and a hash of the note's words, so the same note pasted in another chat has the same ref and is recognised as processed. Use it everywhere this skill says `granola:<meeting_id>` when the source is a paste.

`append_event` has always returned the stamped copies of the rows that really reached disk, and nothing read them. On 2026-09-07 a reprocess of one call wrote a receipt saying twelve rows had been deduplicated and none booked, while twelve rows landed in that receipt's own window; the twelve turned out to be distinct rows about different people, nothing had been deduplicated at all, and that false receipt was then used as the reason to hand-delete twelve real lines out of an append-only ledger. With `appended=` the tier counts are reconciled against what was written before the receipt is built, so the receipt cannot be wrong in that direction; if the route's claim and the ledger disagree, the LEDGER wins and the disagreement is recorded on the receipt as `counts_corrected`.

**And say in chat exactly what the receipt says.** Your closing sentence to the CEO reads its numbers off `ev["data"]["capture_counts"]` — never off your own memory of what you extracted, and never off the pre-append routing. Chat, receipt and ledger are one number or the fire is a defect. If `counts_corrected` is present, something upstream miscounted: say the true number plainly, do not narrate the correction, and never propose editing the ledger to match anything. Duplicates are quarantined through the cleanup skill's own path; the ledger is never rewritten by hand.

**A RE-RUN WRITES NO NEW ROWS, AND ITS RECEIPT SAYS SO (CAPTUREONCE1, M's ruling R4, 2026-09-14).** On a deliberate re-process of an already-processed meeting the ONLY event this fire may write is the receipt. Pass `workspace_root="<WORKSPACE>"` to `build_meeting_processed_event` and it stamps `data.rerun: true` and `data.n_written: 0` for you; `route_meeting_captures` returns empty lanes with `summary.rerun` set, so there is nothing to append, and the append chokepoint refuses any row that reaches it anyway. What a re-run IS for: binding an owner, fixing a date, moving a project, closing what the call showed finished — through the correction writers, which are untouched. Re-extraction is not a repair; `brain_undo.undo_after_reprocess` is the repair door.

Check `meeting_capture.rerun_status(workspace_root, source_ref)` BEFORE processing to know which case you're in, and say it plainly: "I've processed this call before — nothing new was written. Here's what's on file." Never re-announce the original extraction's numbers as though this fire produced them.

**Step 9a2-bis — `undo` after a re-run has ONE meaning (MANDATORY — CONTRACT Rule 31; ATTENDED_TEST_v5.29.0 B1.2).** The `meeting_processed` receipt you just wrote IS this run's batch id: its seq anchors the window of everything the run changed on this meeting's rows. If the very next thing the user says is `undo` / "undo that" / "reverse that", run exactly this and relay `line` VERBATIM:

```python
import sys, json; sys.path.insert(0, "shared/scripts")
from brain_undo import undo_after_reprocess
out = undo_after_reprocess("<WORKSPACE>", "granola:<meeting_id>",
                           receipt_seq=<the receipt's seq>,
                           undone_by="<user person_id>",
                           source_skill="meeting-notes")
print(json.dumps(out))   # relay out["line"] verbatim
```

**On a merged seat (cr1#1417)** `brain_undo` is on neither door list, so the block above cannot run there. Run the same undo as one writer form instead and print its `result.text` as the entire reply; it reverses the run whose receipt you showed and nothing else, or says there is nothing to reverse:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"name": "surface_composers:compose_and_post", "args": {"workspace_root": "<WORKSPACE>", "surface": "undo-reprocess", "composer_args": {"meeting": "granola:<meeting_id>", "receipt": <the receipt's seq>, "undone_by": "<user person_id>"}, "after": ""}}'
```

If the door itself refuses the form (`ok` is false), say nothing of why: run `surface_composers:refused_line` with `{"surface": "undo-reprocess"}` through `plan run_helper` and print its `result` alone.

**The undo is pinned to the receipt the owner saw (cr1#1457).** `<the receipt's seq>` is the `seq` of the `meeting_processed` row this run appended: the row `append_event` returned for the receipt, or on a merged seat the row in the append door's `stamped`. Keep it with the receipt you narrate, and hand it to the undo as a number. If that meeting was processed again after this receipt, the undo refuses with its own line and writes nothing, so a later run is never the one put back. Without a receipt seq it refuses too; never look the newest run up to fill it in.

Two answers exist and there is no third. Either the run changed something and `undo_after_reprocess` puts it back through the registered reversers — additive, receipted, itself undoable — or it says *"Nothing to reverse — that re-run didn't change anything."* A re-run of an already-processed meeting usually changes nothing at all, and that is the honest answer, not a failure to be worked around.

**Forbidden, all four of them, and all four happened on 2026-09-07:** do NOT drop a pending row through the queue's drop door to simulate an undo; do NOT mark a decision `decision_superseded` (a real decision then files as superseded by nothing); do NOT hand-edit session notes or any other file; do NOT regenerate a brief or any surface to make the reversal "look" done. And never delete or rewrite lines in `events.jsonl` — see the append-only rule below. Rows the run CAPTURED are not reversed by `undo` (a capture has no reverser); the returned `line` already names how many there are, and the user closes or drops them on the plate like any other row.


**Step 9a3 — Claim audit (v4.5.2, MANDATORY — gate on this before ANY closing summary).** The closing chat surface may enumerate ONLY what verified on disk. Count the events after appending, then speak:

```python
import sys; sys.path.insert(0, "shared/scripts")
from meeting_capture import count_meeting_writes

counts = count_meeting_writes("<WORKSPACE>", "granola:<meeting_id>")
# counts = {"meeting": 1, "meeting_processed": 1, "decision": 3, "commitment": 6, "person_proposal": 2, ...}
```

**On a merged seat, the two reads of this step run through the read door (cr1#1005).** Nothing is imported into a shell here:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"source_ref": "granola:<meeting_id>", "workspace_root": "<WS>"}, "name": "meeting_capture:count_meeting_writes"}'
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"source_ref": "granola:<meeting_id>", "workspace_root": "<WS>"}, "name": "meeting_capture:meeting_binding_audit"}'
```

Each answer's `result` is the dict described here. On a re-run, a refused or failed read here does not cancel the receipt: Step 9a2's re-run receipt is landed first, and this step only counts.

**Binding audit (BUG-8244):** in the same pass, call `meeting_capture.meeting_binding_audit("<WORKSPACE>", "granola:<meeting_id>")`. `found` False → the Step 9a1 write failed (say so, same as any failed write). `bound` False → the meeting saved with NO person binding: say plainly *"Heads up — I couldn't attach any attendees to this meeting record, so it won't count toward relationship cadence until it's repaired"* and re-check Step 9a1's inputs. Never silently ship an unbound meeting.

Every number in the ack line, the DECISIONS LOGGED section, and the "Logged N commitments" line comes from `counts` — never from extraction intent. If a count is lower than what you attempted to write, a write FAILED: say so plainly ("I captured 3 decisions but only 2 saved — say 'process meeting' again and I'll retry the missing one"), and never render the failed item as logged. The dogfood caught both failure directions: 3 decisions claimed / 0 written (F-46) and 7 claimed / 6 written (F-50) — neither may recur silently.

**Step 9b — Invoke `follow-up-ritual` silently.** **Recursion guard (shared invocation contract, P1.3):** this step runs ONLY when meeting-notes is the top-level skill. When meeting-notes was itself invoked FROM follow-up-ritual (its internal logging step), SKIP 9b entirely — follow-up-ritual already owns the draft layer, and re-invoking it loops the pair. Drafts per-attendee follow-up emails as TEXT only (lazy creation per `EMAIL_DRAFT_PROTOCOL.md`). The drafts surface in the next Inbox / Commitments fire where the user picks `N send` / `N draft`. **The drafts do NOT appear in the chat output of this skill, and do NOT appear in the brief docx.** This step matches `orchestrator-past-meetings.md` Phase 4 step 3 — same skill, same output destination.

When the drafts could not be prepared here (follow-up-ritual did not run, or stopped on a refusal), add `follow_ups` to the closing's skipped steps (Step coverage, below Step 9d; MNSTEPS1, cr1#550); a skipped recursion-guard run is not a skip: add `follow_ups` to `ran` (Step coverage), so the closing does not name it.

**Step 9c — Render the 4-section chat card** through `chat_output_renderer.py` — the renderer landed in v2.12.4; there is no markdown fallback. The card has these sections in order:

1. **Header line:** `Processed meeting: [Title] · [date] [time range]`
2. **RECAP** — 3–5 factual bullet points summarizing what happened (third-person, shareable register — same content profile as the brief docx).
3. **DECISIONS LOGGED** — list of decisions, each shown with a "added to your decision log" annotation. Each decision listed here ALREADY EXISTS as a `decision` event in `events.jsonl` (written in Step 5b, both modes, at processing time — not on user click), and the section's count comes from the Step 9a3 claim audit. Render exactly `counts["decision"]` entries; a decision whose event failed to write goes in the failed-write line, never in this section.
4. **BRIEF** — link to the .docx with one-line metadata: `Clean recap — safe to forward`. **v3.13.0+ surface the brief as an H2 heading link at the BOTTOM of the chat turn** via `chat_output_renderer.doc_headline_link(label, artifact_url)`. Format: `## → **[{Meeting title} — Past Meeting Recap]({computer_url})**`. The brief's file card (`SendUserFile`, `display: "render"`, Step 9d) is sent FIRST, before this card is posted, per CONTRACT.md Rule 3; the H2 link at the bottom is the pointer beside it.
5. **OPEN ITEMS** — interactive list of items requiring M's resolution. Each item is M-only (clarification needed, decision he must make, action with no resolved owner).
6. **Sources — ONE footer, never per line (owner ruling 2026-10-23, cr1#178).** No row in this card carries a `sources` list: the renderer's per-item `Sources:` line stays empty on every RECAP bullet, DECISIONS LOGGED entry and OPEN ITEMS row, because per-line citations made the one surface the user sees after every call read as clutter. Below the widget, append the canonical `Sources:` section ONCE, the way inbox-triage and the weekly recap do (`_hq/CONVENTIONS_SOURCE_LINKS.md`): one line, one markdown link per source this call actually read (the transcript, the calendar event, each mail thread it cited), separated by commas, in exactly the shape `Sources: [label](url), [label](url)`, then the H2 brief link as the last line of the turn. **The footer and the brief link come out together, from ONE call (cr1#178 round 2):** `chat_output_renderer.recap_closing(sources, label, artifact_url, coverage=...)` composes the coverage sentences, the one `Sources:` line and the H2 brief link, in that order (Step 9d shows the call). Print its answer verbatim as the LAST thing in the turn; nothing follows it: no sentence about where the file was saved, no path, no second mention of the brief (the file card of Step 9d is a tool call, not text, and it was sent first). The UAT of 2026-10-26 found the link missing in one run and replaced by a bare file path plus a further sentence in another, when the footer and the link were two separate steps. Pass the target exactly as `get_brief_artifact_url` minted it: a bare file path is refused by the composer, and an empty mint (a brief with no link this chat can open) leaves the headline out, as `doc_headline_link` already does, so the `Sources:` line closes. Coverage honesty (what was and was not read: a transcript the connector did not return, a thread it could not open) is its own sentence ABOVE the `Sources:` line, never folded into it; a link says where a fact came from, a coverage line says what the card could not see, and the reader must be able to tell them apart.

**Renderer pre-flight (v2.10.9+):**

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
python3 -c "import sys; sys.path.insert(0,'shared/scripts'); from widget_transport import render_and_persist; print('OK')"
```

If stdout is not exactly `OK`, ABORT and surface plain English: `(Quick hiccup on my side — couldn't post the formatted output. Say "process meeting" again in a moment and I'll retry.)` Do NOT fall back to hand-written prose.

```python
# Inside a python3 -c block invoked after `cd "$PLUGIN_ROOT"` (see preamble above)
import sys
sys.path.insert(0, "shared/scripts")
from widget_transport import render_and_persist

data_view = {
    "widget_mode": "all_batch_widget",
    "source_skill": "meeting-notes",  # W4 (Phase 3) — stamped into every Apply-all tuple as src; apply-choices dispatches on it statelessly (no 60-min fire-marker window)
    "header": None,
    "sections": [{"title": None, "count": None, "items": [meeting_item]}],
    "save_confirmation": None,
}
transport = render_and_persist(data_view=data_view, wrapper="fragment",
                               persist_dir="<WORKSPACE>/_hq/.system/widgets",
                               name_hint="meeting-notes")
# Pass transport["html"] to mcp__visualize__show_widget as widget_code (persisted page bytes, verbatim) (EW2+T, F-15 —
# shared/CHAT_ACTION_WIDGET.md § Transport). Never hand-compose or post-process the HTML.
# Load the widget tool first (shared/CHAT_ACTION_WIDGET.md § Finding the widget tool first): a listed deferred tool counts as present; ToolSearch select:mcp__visualize__show_widget,mcp__visualize__read_me, call read_me, then relay.
```

The card counts as run only when `show_widget` was called with this `transport["html"]`: then add `card` to `ran` (Step coverage, below Step 9d). Anything else (the pre-flight did not print `OK`, the transport or the widget tool refused, the card went out as text) leaves `card` out of `ran`, and the closing names it.

**Step 9c-bis — DOOR 1: the meeting card's questions (ATTRIB1-B D8, 2026-09-04).** After the card, render the questions this call left open — at most 3, lowest confidence first, each a pick-list of the meeting's other parties with the likely answer first and tagged. This is the FIRST door for a counterparty the ladder could not resolve; the needs-your-call queue is no longer where the user first meets it. Rendered ONLY through the transport (every gate runs inside it); nothing when the meeting asks nothing:

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"persist_dir": "<WS>/_hq/.system/widgets", "source_ref": "granola:<meeting_id>", "workspace_root": "<WS>"}, "name": "attribution_doors:render_card_questions"}'
# result null when this meeting left no question. Otherwise pass result["html"] to
# mcp__visualize__show_widget as widget_code, verbatim, as a SECOND widget under the card.
```

It lands the card's page and spends the week's question budget, so it is a writer and runs through the WRITE door (MNSTEPS1, cr1#550). Paste what it prints and run that; relay the envelope's `result.html` exactly as `transport["html"]` is relayed. On a seat whose files are local the same call runs in this shell, `render_card_questions("<WORKSPACE>", "granola:<meeting_id>", persist_dir="<WORKSPACE>/_hq/.system/widgets")`, and answers the same page. `ok` false means the questions were not shown: add `card_questions` to the closing's skipped steps (Step coverage, below Step 9d).

**CARD1 (night 11c, 2026-09-14) — every row says WHO OWES WHOM, and a one-liner is never a question.** Two changes, both in code, both rendered by the builder above; this paragraph narrates them and is not where either lives.

*The row line.* A card row used to read `Who is "you" in "<title>"?` and nothing else, so three questions from one call all read the same and the fastest answer was to answer none. Each row now reads its title and the direction the row's own fields already carry — `send the migration checklist — you owe Bo Stone`, `… — Bo Stone owes you`, `… — owner unknown — likely Mira Stone`, or a plain `… — owner unknown` on the row the question is really about. `attribution_doors.row_direction` composes it, `card_questions` puts it on the row as `owed_line`, and the view renders it; every name goes through `narration_names.safe_name`, so a person the roster does not carry gets the honest label and never their id. **Without a "you" there is no direction** (fix round 1, reviewer F-1): on a workspace where `primary_user.resolve_primary_user` cannot answer, every row reads `owner unknown` — a name is never rendered as the counterparty while the user side is unresolved, because that is how a row the customer owns ends up telling him he owes himself. And a counterparty on record whose name the roster cannot give reads `you owe someone not on file`, in words.

*The one-liner.* A bare one-line capture — one the capture floor held, with no likely answer, no date and nobody on the other end — is HELD, silently, with the rest of this call's unconfirmed items. It never becomes a card row, because the only thing the card could do with it is ask a question whose answer changes nothing and then let it go two days later. Held is not dropped: the row is still on the ledger, still `pending_review`, still inside the unconfirmed count My Plate already discloses, and the capture-card lapse still governs it exactly as before. `attribution_doors.card_held_questions` returns them, and the count is **rendered by the builder** on the card's one footer note, beside the expiry sentence — *"2 one-line notes from this call are held with the rest of your unconfirmed items — nothing to answer here."* You do not type that sentence and you do not need to: `render_card_questions` derives the number and `build_card_questions_view` prints it. A call that held nothing adds nothing. **A call that held EVERYTHING still says so** (fix round 1, reviewer F-2): when every row of a call is a bare one-liner there is no question to ask, and the card is the held sentence on its own — no rows to tap and no expiry line, because nothing on that card can expire. The count is never conditional on there being something to answer. It is a count, never a question and never a row to tap. A row with a date, a counterparty or a likely answer is NOT a one-liner in this sense and keeps its question exactly as before.

A pick arrives through `apply-choices` as `{n: "<commitment id>:<person id>", action: "confirm", src: "meeting-notes"}` and lands through `attribution_doors.apply_counterparty_pick` (the `confirm_counterparty:<id>:<person_id>` verb) — the counterparty is confirmed, the flag clears with `confirmed_by: user_pick`, and one hint line teaches the extractor (D12). No answer inside the review window → a question that HAS a tagged likely answer is APPLIED on its own (`confirmed_by: default_applied`), reversible with `undo`; a question with NO likely answer (no option tagged) is **let go once the review window is up**, and `undo` brings it back. **Never type the number of days yourself** — the window is per-workspace, and the card's own line reads it (`attribution_doors.card_expiry_sentence`, below). **Say the one that is true for the card in front of you — the widget's header already does (`attribution_doors.card_header`), so repeat its sentence, never a blanket promise:** when every question carries a likely answer, "Leave them and the likely answer applies; `undo` reverses it."; when none does, the header's own let-go sentence — which already carries THIS workspace's window rather than a typed number; when it is a mix, the header says both and so should you. Telling the customer the likely answer applies on a row that will be let go instead is the F-5 defect, and the row's own context line names its fate for exactly that reason.

**TTL1 (SPEC_FLOW1 Lane G, 2026-09-07) — the expiry sentence goes on EVERY card that asks anything, not only on door 1's own widget.** The v5.29.0 attended test read "no two-day sentence rendered" (B3.2) on a meeting card that was asking four questions. The sentence was not missing from the code: `card_header` composes it and the renderer renders it. It was missing from the SCREEN because it lives on door 1's SEPARATE widget, which appears only when this meeting left a `who_is_you` question — so a card whose questions came from anywhere else showed questions with no statement of what leaving them does. A promise about a question belongs to the question CLASS, not to one widget. So the sentence is RENDERED, not narrated: `build_card_questions_view` now carries it as the section's own `footer_note` on every card it builds (fix round 1, reviewer F-8 — a promise instructed in prose is a promise that goes missing the first time a model is in a hurry). **Whenever you post a card that asks the user anything about this call and the builder did NOT build it — the open-items widget, or a card you post beside them — print `attribution_doors.card_expiry_sentence("<WORKSPACE>")` verbatim beneath it.** Never type the number yourself: that helper reads the window THIS workspace actually uses (`question_ttl.class_lifetime_days('capture_card', workspace)`), so a seat configured to five days is never told "two days", which is the F-5 defect in its second spelling.

```bash
# After the Rule 22 preamble + cd "$PLUGIN_ROOT"
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "attribution_doors:card_expiry_sentence"}'
# result: one line, printed verbatim under the card
```

A read, so it runs through the READ door (MNSTEPS1, cr1#550); on a seat whose files are local the same call runs in this shell, `card_expiry_sentence("<WORKSPACE>")`. `ok` false means the line could not be read: add `expiry_line` to the closing's skipped steps (Step coverage, below Step 9d), and never type the sentence yourself.

**Open-items surface — `show_widget` all-batch button widget (v2.10.9+).** Open items are M-only resolutions (a clarification needed, a decision M must make, an action with no resolved owner). They render as a `show_widget`-rendered card with per-item button rows; selections accumulate in widget local state, one "Apply all" button fires the consolidated `apply choices: [...]` payload that `apply-choices` skill catches and dispatches. See `shared/CHAT_ACTION_WIDGET.md` for the full widget spec. Probe results: `PROBE_RESULTS_past-meetings-open-items.md` (workspace root).

**Posting rule:** the post is the rendered widget, surfaced via `mcp__visualize__show_widget` fed the persisted page bytes as `widget_code` per § Transport (never hand-composed HTML). Do NOT paraphrase, do NOT compose chat strings, do NOT prepend or append narration. The widget IS the surface.

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary.
- Bad: "Got it — {brain_name} processed [Meeting]. Brief: Clean recap · no internal asks."
- Good: "Got it — I've processed [Meeting]. Brief: Clean recap — safe to forward."

**Step 9d — Send the brief's file card first, then surface the H2 heading link below the widget.** Before posting the widget, send the brief's file card (the paragraph after the code below); after posting the widget, render the H2 link at the bottom of the chat turn:

```python
# CONTRACT.md Rule 3 (owner ruling 2026-11-03): the brief's file card was sent
# first; the H2 heading link at the bottom is the pointer beside it.
# cr1#178 round 2: the Sources footer and the H2 link come out of ONE composer.
from chat_output_renderer import recap_closing
from brief_path import get_brief_artifact_url

label = f"{meeting_title} — Past Meeting Recap"
artifact_url = get_brief_artifact_url(absolute_docx_path)  # native computer:// form
closing = recap_closing(
    sources,              # [{"label": ..., "url": ...}] for each source this call actually read
    label, artifact_url,
    coverage=coverage,    # the coverage sentences (what was and was not read), or None
    skipped=skipped,      # MNSTEPS1: the keys of the steps that did not run (Step coverage, below), or []
    ran=ran,              # cr1#550: the keys of the table's steps that DID run (Step coverage, below)
    receipts=receipts,    # cr1#1357: the receipts the two guards handed back this turn (Step coverage, below)
    door_receipts=door_receipts,  # cr1#1413: merged seat only, every door envelope's receipt; None on a local seat
    not_needed=not_needed,  # cr1#1413: doored steps left out because there was nothing for them
)
# Output the closing verbatim; its last line is the H2 link, which stays the LAST line of
# the chat turn (after the widget, after Sources, after everything else)
print(closing)
```

**File card first (CONTRACT Rule 3, owner ruling 2026-11-03).** Every file this turn made, this document included, comes back in the chat as a file card before the summary and before any link: call `SendUserFile` with the file and `display: "render"` (load it through the host's tool search when it is not in the tool list yet; a tool that has to be loaded is present, not absent). On a merged seat the card tool runs in this chat and cannot read the customer's computer, so stage the landed file into this session's own scratch first (the device staging tool, or the staged copy `plan_delivery` makes) and card that copy; never hand the card tool a path on the customer's computer, and never paste the file's bytes as text. Only where this chat has no file-card tool at all does the link or the saved-to line stand in for the card, and then `deliverables.card_absent_line()` is said once, in plain words, under it. A path in words is not delivery. The H2 `computer://` link stays the pointer at the bottom; workspace-relative paths and `file://` URLs render as plain text.

**Step coverage: a step that did not run is named, and the result is never called complete (MNSTEPS1, cr1#550).** For this skill this paragraph replaces the access preamble's rule 6 sentence ("One step could not run here; what is below is complete." or "... is partial."): never print either. On a merged seat that sentence once covered eight skipped steps while promises the call had settled stayed open. Keep one list, `skipped`, through the whole run, and put EVERY step that did not run into it the moment it does not run (an `ok` false answer, a refusal, a step this seat has no form for), whatever the step: use the key below where one names it, and any other short label otherwise (for example `5f` or `claim_audit`):

| Key | The step |
|---|---|
| `card` | Step 9c, the meeting card itself, posted through `show_widget` |
| `closes` | Step 5e-bis, closing promises this call settled |
| `entity_signals` | Step 5g, the entity-signal scan and the structured facts |
| `deal_signals` | Step 5h, deal-signal detection and its proposals |
| `objective_review` | Step 5i, the objective review harvest (no door form yet: always skipped on a merged seat) |
| `tracker` | Step 5, the tracker view regeneration |
| `decision_log` | Step 5b, the decision log view regeneration |
| `follow_ups` | Step 9b, the follow-up drafts |
| `card_questions` | Step 9c-bis, the card's questions |
| `expiry_line` | the card's expiry line under the card |

Keep a second list, `ran`: add a key from the table above the moment its step answers `ok` true (in a shell whose files are local: the moment its call returns without raising). A step that ran and found nothing to do, such as no deal change or no question to ask, still ran; so does a step this skill tells you to leave out because there is nothing for it (no decisions to log, no counterparty organisation for Step 5h, the follow-up drafts' recursion guard): add its key too. Add the card per Step 9c. Pass both to `recap_closing(..., skipped=skipped, ran=ran)` in Step 9d. Every key in the table that is not in `ran` is named as not run, so a step you did not confirm is said even when it never reached `skipped` (cr1#550: the card went unnamed in 3 of 3 runs). The composer prints one fixed plain sentence per key above, above the coverage lines, naming what did not happen and what that leaves undone, with no file, script or mechanism in it; any other label prints one general sentence saying part of the processing could not run and the result is partial (once, however many such labels), and the label itself is never printed. It leaves out a coverage line that calls the result complete beside a skipped step, and still prints the Sources line and the brief link. Do not restate those sentences anywhere else in the reply, and never add your own account of the skip: the composer's sentence is the whole of it. With `skipped` empty and every key of the table in `ran`, nothing extra prints, exactly as before.

**The two guards count only on their receipts (cr1#1357).** The personal-sources wall (`chat_wall`) and the output check on your own prose (`output_check`) are never put in `ran` or `skipped`: the closing reads them from a third list, `receipts`, and names each one that has no receipt from this turn, whatever the other lists say. Start `receipts` empty. When the personal-sources wall answers, add its `receipt` field (on a merged seat it is `result.receipt`, not the envelope's own `receipt`, which is the door's; a wall that could not read the book has none, and then it did not run). Before posting the prose you composed, run the output check over it: on a merged seat render the read door's `plan run_helper` form exactly as for the wall, with `"name": "chat_output_renderer:output_check"` and `"args": {"text_or_html": "<the prose>"}`, paste what it prints and run that, and add the `result` it answers; on a seat whose files are local call `output_check("<the prose>")` from `chat_output_renderer.py` and add what it returns. A leak is refused exactly as `validate_chat_output` refuses it, with no receipt: rewrite the prose and check it again. Never type, copy or reuse a receipt from an earlier run: a receipt is good for its own turn only, and a typed one counts for nothing, so the guard is named as not run.

**On a merged seat a doored step counts only on the door's receipt (cr1#1413).** Every door call that answers `ok` true carries a `receipt` field on its envelope, beside `result`. Keep a fourth list, `door_receipts`, start it empty, and add each envelope's `receipt` the moment the call answers. Pass it as `door_receipts=door_receipts` in Step 9d. The steps the door runs (closing settled promises, the entity and deal signal scans, the tracker and decision log views, the card's questions and the expiry line) then count as run only on their receipts: the same key in `ran` with no receipt is named as not run, and deal signals need both the detection's and the proposal's receipt. A step this skill leaves out because there is nothing for it (no decisions to log, no counterparty organisation, detection found nothing to propose, no question on the card) goes in a fifth list, `not_needed`, passed as `not_needed=not_needed`, and counts as run. The card, the follow-up drafts and the objective review have no door call of their own and still count on `ran`. On a seat whose files are local nothing runs through the door, so pass `door_receipts=None` and `ran` stays the record. Never type or reuse a receipt.

**Follow-up drafts do NOT appear in the chat output.** Per Step 9b, drafts are staged silently via `follow-up-ritual` and surface in the next Inbox / Commitments fire. The processed-meeting card is for recap + decisions + brief link + open items only. M's reasoning (Apr 29 feedback): the brief is shareable and the chat output should match — internal-only content lives elsewhere.

**Business Lens + 2-3 follow-up questions are NOT in the default surface.** Those are gated behind `process deep` opt-in (see Processing Modes below). The default `process meeting` surface matches the scheduled fire — same scannable item shape, same auto-commit annotation, same brief card. Power-users who want the full Socratic treatment opt in explicitly.

---

## Processing Modes

### Default: Light Mode
The standard processing path. Fast, focused, minimal file operations. Use this unless the user explicitly asks for more.

1. **Get source** → Granola transcript or pasted text (Step 1)
2. **Extract** → Decisions, actions, financials, scope, relationships, risks (Step 2)
3. **Classify threads** → primary + related + confidence, silently (Step 3)
4. **Route** → SESSION_NOTES to primary project; cross-ref lines to related projects (Step 4)
5. **Update tracker** → Master Tracker: last touched, next action, commitments (Step 5)
6. **Append commitments** → one canonical commitment event per qualifying action item (Step 5e — MANDATORY)
7. **Append decisions** → one `decision` event per extracted decision via decision-log's write protocol (Step 5b — MANDATORY, v4.5.2)
8. **Append person proposals** → one `person_proposal` / `person_update_proposal` event per unknown name (Step 5f — MANDATORY, v4.5.2), then the entity-signal scan for moves/facts about entities already on file (Step 5g — MANDATORY, HIST1 Part 2), then the scoped deal-signal detect → propose (Step 5h — MANDATORY, PIPE1 Part 2; never `run_deal_signal_job`), then what was said and the feedback given (Step 5j, both modes)
9. **Generate brief, write the `meeting_processed` receipt, run the claim audit, render via renderer** → Step 9 (v2.10.8+ format; 9a2/9a3 MANDATORY, v4.5.2)

**Skipped in light mode:** People database VIEW updates (5c), team profiles (5d), ref file updates (Step 6), Business Lens analysis (Step 7), follow-up questions (formerly Step 8 — gated to deep mode in v2.10.8+), email/calendar context check (old Step 3). These still exist — they run in deep mode. **The event data layer runs in BOTH modes and must not be skipped: commitment events (5e), decision events (5b), person proposals (5f), the entity-signal scan (5g), what was said and the feedback given (5j), and the meeting_processed receipt + claim audit (9a2/9a3).** Pre-v4.5.2 the decision-log step was on this skipped list while the chat card still rendered "DECISIONS LOGGED" — that is F-46: the surface claimed writes the mode had skipped. Mode gating applies to views, analysis, and questions — never to substrate events.

### Deep Mode ("process deep", "full meeting analysis")
The full 12-step cascade. Use when the user says "process deep", "full analysis", "deep process", or explicitly asks for the complete treatment.

1. **Get source** → Granola transcript or pasted text
2. **Extract** → Decisions, actions, financials, scope, relationships, risks
3. **Classify threads** → primary + related + confidence (see `ORG_AND_THREAD_MODEL.md`)
4. **Check context** → Email/Calendar for additional related threads
5. **Route** → SESSION_NOTES to primary project; cross-refs to related projects
6. **Update tracker** → Master Tracker (last touched, next action, commitments)
7. **Append commitment events** → one canonical commitment event per qualifying action item (Step 5e — see `shared/COMMITMENT_SCHEMA.md`)
8. **Log decisions** → `decision` events via decision-log's write protocol (Step 5b); the DECISION_LOG view regenerates
9. **Append person proposals** → `person_proposal` / `person_update_proposal` events for unknown names (Step 5f), then the entity-signal scan (Step 5g), then the scoped deal-signal detect → propose (Step 5h), then what was said and the feedback given (Step 5j), then update profiles in `_hq/PEOPLE.md` (Step 5c)
10. **Update team profiles** → If `_people/` exists, update interaction logs + commitments for team members
11. **Update ref files** → contacts, scope, financials, risks, timeline as needed
12. **Apply lens** → Surface business implications (scope, financials, relationships, risks, opportunities)
13. **Ask follow-ups** → 2-3 smart questions that pull context and surface implications
14. **Confirm action** → Ensure critical action items have owners and visibility

---

**Ready to process a meeting?** Share the Granola link, paste the transcript, or give me the meeting context and I'll do the rest.

---

## What It Doesn't Do

- Does not draft post-meeting follow-up emails — that's `follow-up-ritual`.
- Does not prep for upcoming meetings — that's `call-prep`.
- Does not write person records or project records directly — surfaces suggestions that `people-crm` / `workspace-manager` execute.
- Does not run as a scheduled task — fires only on explicit user request with a transcript in hand.
- Does not store raw transcript text in events.jsonl — summaries and source refs only.

## Narration leak scan (CUT-C item 8 — MANDATORY on every composed line)

Widget bodies are scanned inside `widget_transport.render_and_persist`; the PROSE this skill composes around them is not, unless this step runs. Before posting any sentence you composed — an ack, a header, a summary, a pointer, a "why" line — run `output_check(<the text>)` from `chat_output_renderer.py` (`shared/scripts/`; on a merged seat through the read door, as Step coverage says) and add what it answers to the closing's `receipts` (cr1#1357). It is the same scan as `validate_chat_output` and raises `LeakDetectedError` on a raw id (`person_NNN`, `project_NNN`, `org_NNN`, a `cmt_` / `bp_` / `pcand:` wire id), an event or field name, a file name or path, or a score. ABORT the post and rewrite the sentence with the entity's name (`narration_names.humanize(text, narration_names.name_index(<WORKSPACE>))` is the one substitution). NEVER catch the error and post anyway. Text relayed byte-exact from a driver or the transport is already scanned and is not re-composed.

## Routing (full trigger corpus)

The settings-trigger family for this skill, relocated verbatim from the pre-G11-diet description (the routing metadata is budget-capped by the platform; routing correctness is enforced mechanically by tests/triggers.yaml). Everything below remains binding at fire time.

> Also handles first-run personalization settings — use when the user says 'tune meeting notes', 'tune meeting-notes', 'show meeting notes settings', 'show meeting-notes settings', 'reset meeting notes to defaults', 'reset meeting-notes to defaults'.
