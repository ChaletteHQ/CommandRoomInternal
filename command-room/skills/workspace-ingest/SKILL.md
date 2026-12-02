---
name: workspace-ingest
surfaces: both
description: "Underlying two-layer ingest pipeline: extract context (people, projects, decisions, memories) from a source AND optionally copy its documents into workspace project folders. Fires on: 'ingest this folder' / 'ingest folder [path]', 'ingest [source] into my workspace', 'bootstrap my workspace from [source]'. Preview-and-confirm before any write; AUGMENT mode on existing data (dedupe makes re-runs no-ops); undo is snapshot-based and removes only what its own log recorded as created. Routes: pure context extraction lands in ingest-context; pure file filing in file-documents; this skill runs the combined pipeline. Does NOT fire on 'drop everything that import captured' (commitment-backlog-sweep — commitment rows, not entities and files), 'scan my desktop' / 'sort my downloads' alone (file-documents)."
template_version: 2.0.0
---

# Workspace Ingest (v2.14.20+ — merged with context-ingestion)

Takes any folder you point at and does two things in one pass:

1. **Layer 1 — Context extraction (always-on, deterministic, idempotent).** Walks the source for people, projects, orgs, decisions, commitments, memories, and project-context narrative. Adds them to your existing data substrate (`_hq/data/entities.json` + `events.jsonl` + `aliases.json`). Atomic writes; new entities/events deduplicated against what's already there via id/fingerprint match. Reversible by editing the JSON.
2. **Layer 2 — Document filing (opt-in, with preview-and-confirm).** For source folders that contain actual documents (employee reviews, 1:1 notes, contracts, meeting transcripts, decks, deliverables), classifies each file by which project it belongs to, presents the classification as a preview widget, and copies confirmed files into the workspace's project folders. Source files are never moved or deleted. Workspace gradually becomes your filing cabinet.

The merged skill replaces both `workspace-ingest` (the data-substrate parser) and the now-retired `context-ingestion` skill (the random-files-into-projects sorter). v2.14.20 consolidated them because the user mental model is the same: "I have stuff somewhere, pull what's useful into Command Room." See the staging repo's `CHANGELOG.md` v2.14.20 for the design rationale.

**Default mode is AUGMENT.** The expected post-onboarding use case: a customer with an established workspace (entities.json already populated by onboarding) wants to pull in supplementary material — their ChatGPT memory, a folder of employee files, a legacy Downloads pile of meeting notes. The skill adds context + files on top; the existing workspace is preserved.

**BOOTSTRAP mode** (create the data substrate from scratch on first install) is rare in v2.14.20+ — onboarding handles the typical fresh-install case without invoking this skill. Bootstrap fires only when the target workspace genuinely lacks `_hq/data/entities.json` AND the source is a structured prior workspace (v1.x / v2.x / ChatGPT export). Random-folder ingest in bootstrap mode is rejected (random files don't make a viable substrate).

---

## Writer Contract

Before writing, read `shared/WORKSPACE_API.md`. All writes follow the File Ownership Map, Write Protocol, and Append Protocol.

You are the **one-time ingester + file migrator**. You write:

**Data substrate (from parsed registries):**
- `_hq/data/entities.json` (create from parsed source)
- `_hq/data/events.jsonl` (create, one event per parsed decision / meeting / interaction / status change / commitment)
- `_hq/data/aliases.json` (org and project rows from the parsed nickname / @handle / abbreviation mappings; a person's spellings go through the writer, see **Person spellings** in Phase 4)

**Migrated files (copied from source into correctly-shaped folders):**
- `[Project]/SESSION_NOTES_<folder name>.md` (migrated from v1.x `_hq/sessions/` or custom session notes)
- `[Project]/meetings/*.md` (migrated meeting transcripts, Granola exports, call notes)
- `[Project]/deliverables/*` (migrated PDFs, .docx, .xlsx, .pptx, markdown deliverables)
- `[Project]/PROJECT_CONTEXT.md` (seeded from parsed PROJECT_BRAIN.md content; this is the v2.7.1 replacement for per-project skills)
- `_hq/intel/*` (migrated intel / research / briefings)
- `_hq/briefings/*` (migrated morning briefings, automation scans, cleanups)

**Report + audit trail:**
- `_hq/INGEST_REPORT.md` (one-shot report of data + file migration — counts, file-by-file disposition, warnings, source shape, rollback path)
- Nothing for a file that matches no project: it stays where it is at the source, and the run log records it as `left_at_source` (cr1#1581). Older runs parked such files in `_hq/_ingest-queue/`; nothing writes there now.
- `_hq/_ingest-undo.jsonl` (append-only log of every write this run makes — a `run_start` header line per run, then one line per file copy / merge / data write, with source path, destination path, sha256, timestamp, and whether the destination was CREATED by this run or already existed)
- `_archive/ingest_source_YYYY-MM-DD/` (full backup of the source folder — reference copy; the source is never mutated, so this is belt-and-suspenders, not the rollback point)
- `_archive/pre-ingest-data_[ts]/` (Phase 3.9 snapshot of the target workspace's `_hq/data/` taken BEFORE any data write — THIS is the rollback point for substrate; see Phase 3.9)

**Critical rules:**
- **Copy-first, never move.** Every file operation is a copy. The source folder is never mutated.
- **Never delete.** Even after successful migration, the source stays pristine. The CEO decides when (if ever) to delete the source.
- **Every write is logged** in `_ingest-undo.jsonl` so the CEO can ask "undo migration" and this skill can reverse the run: file copies reverse by deleting the destination (source is untouched), merges reverse by stripping the logged section, and substrate writes reverse from the Phase 3.9 snapshot of the records. The activity log is never rewritten by hand, so an undo never takes an entry back out of it (CONTRACT Rule 31); the logged `events_append` seq range is a record of what the run added, not a range to remove. **Undo deletes ONLY what the undo log records as created by this run — never anything keyed on a file attribute like `last_writer`** (an AUGMENT merge stamps `last_writer` on the user's pre-existing substrate; deleting on that key destroys their data).
- **Content-hash guard.** If a destination file already exists with the same sha256 as the source, skip (idempotent re-run). If different sha256, append `.conflict-[ts].ext` and log — never silently overwrite.
- You **do not** modify anything in `[Project]/` folders other than writing the migrated files. You **do not** write views — that's view-generation's job. You **do not** delete the source folder.

After successful ingest, ownership transfers per the File Ownership Map. Re-running on a workspace that already has `_hq/data/entities.json` runs in AUGMENT mode — dedupe makes same-source re-runs no-ops (see Idempotency).

---

## When to Run

### Primary entry — direct user trigger (post-onboarding)

The most common case: a customer with an established workspace says one of the DIRECT trigger phrases (`ingest folder ~/Downloads/employee-files`, `ingest this folder`) to augment their workspace with new material. The focused phrases (`ingest context from [path]`, `scan my desktop`, `ingest my chatgpt export`, `file documents from [path]`) do NOT route here directly — they fire the `ingest-context` / `file-documents` alias skills per the alias split in the description, which enter this same pipeline with the layer pre-selected. Either way the skill detects AUGMENT mode (existing entities.json present), shows a preview, and adds context + files on top.

### Onboarding does NOT auto-invoke (as of v2.7.22 — preserved in v2.14.20)

Onboarding is a fresh-install performance: scan connectors → reveal what's there → seed entities.json → run a real briefing. It doesn't auto-fire `workspace-ingest`. Customers with prior data (v1.x workspace, ChatGPT export) run this skill BEFORE onboarding once, then onboard on top of the now-populated workspace; OR they onboard fresh first and ingest later when they have specific stuff to pull in.

### Mode detection

At Phase 1, the skill detects which mode applies:

| Target state | Source state | Mode |
|---|---|---|
| `_hq/data/entities.json` exists (workspace already onboarded) | Any source | **AUGMENT** — additive writes, dedupe against existing |
| `_hq/data/entities.json` missing (truly fresh workspace) | Structured (v1.x / v2.x / ChatGPT) | **BOOTSTRAP** — create substrate from parsed source (legacy migration path) |
| `_hq/data/entities.json` missing | Random folder of files | **REJECT** — surface plain English: *"Your Command Room isn't set up yet. Run `set up command room` first, then `ingest folder [path]` to pull these files in."* A folder of random files alone isn't enough to start your workspace from scratch. |

The mode determines Phase 4's write semantics (see Phase 4 below).

---

## Orchestration (9 Phases + smart-merge sub-pass in v2.7.4+)

### Phase 1: Accept source path + detect shape

Accept the source path from the user's trigger phrase (or prompt for one). Validate that it exists and is readable.

Detect the source shape using the **Shape Detection** rules immediately below (run here in Phase 1). If shape is ambiguous, ask the CEO: *"I'm seeing a couple of possibilities here — is this [guess A] or [guess B]?"* Pick based on response.

> These rules inspect the **source folder being ingested** to identify its format (`MASTER_TRACKER.md`, `entities.json`, `conversations.json`, etc. found in the *source*) — orientation only. They are NOT reads of the workspace's own Tier 2 view and never drive a workspace surface decision.

#### Shape Detection (order matters — take the first match)

1. **v2.x plugin detected:** Source has `_hq/data/entities.json` (or `data/entities.json` at source root). Read the file; if orgs carry legacy `type` field of `home` | `side` | `personal`, it's v2.0/v2.1 (Parser B). If orgs already have `scope` field, announce "Already on v2.x — nothing to ingest" and exit (not our job to re-ingest already-structured data; re-run migration-v2 Path B-equivalent only if explicitly asked).

2. **v1.x plugin detected:** Source has `_hq/MASTER_TRACKER.md` AND (`_hq/DECISION_LOG.md` OR ALIASES.md visible) AND PEOPLE.md exists with single-table shape (no section headers like `## Co-Owners`, `## Active Clients`, etc.). Also check for plugin-signature files: `WORKSPACE_SCHEMA.md`, `CHANGELOG.md`, a `.claude-plugin/plugin.json` at source root. These signal a plugin-built workspace.
   - **Sub-detect v1.4 vs v1.7 vs v1.8:** check plugin.json version if present. If absent: presence of COMMUNICATION_PROFILE.md → v1.7+; presence of automation-scanner/morning-briefing/stress-test outputs (under `_hq/briefings/` or `_hq/audit-reports/`) → v1.8. Default to v1.4 if unclear.
   - Route to **Parser A** — the parser handles v1.4 / v1.7 / v1.8 variation internally.

3. **Custom markdown detected:** Source has ONE of: `_hq/MASTER_TRACKER.md`, `_hq/MASTER_TRACKER.md` with missing DECISION_LOG + section-nested PEOPLE.md, or any `MASTER_TRACKER.md` at source root. Also covers shapes with PROJECT_BRAIN.md files in project folders. Route to **Parser C**.

4. **OpenAI ChatGPT export detected:** Source has `conversations.json` at the root, OR has both `chat.html` AND `user.json` at the root (the canonical OpenAI export bundle). The presence of `conversations.json` alone is the strongest signal. If source ALSO contains a `_hq/` directory or `MASTER_TRACKER.md`, do NOT route here — that's a Command Room shape that happens to have a stray `conversations.json` file; route to Parser A/B/C instead. Route to **Parser E** for clean ChatGPT-export folders.

5. **Random folder of files detected (v2.14.20+ — was the standalone `context-ingestion` skill):** Source is a folder containing actual deliverable documents — `.docx`, `.pdf`, `.xlsx`, `.pptx`, `.md`, `.txt`, images — but no Command Room registry files (no MASTER_TRACKER, no entities.json, no `conversations.json`). Typical sources: `~/Desktop/`, `~/Downloads/`, a legacy project folder copied from a prior consultant, an unzipped client document drop. Route to **Parser F** (Folder Mode — see `references/folder-mode-parser.md`). Parser F does:
   - Light Layer 1 context extraction: filename / metadata / content sniff to identify mentioned people, projects, orgs (low-confidence; everything flagged in INGEST_REPORT for the CEO to confirm).
   - Heavy Layer 2 file filing: classify each readable file by which existing project it belongs to, present a preview-and-confirm widget, copy confirmed files into project folders. This is the primary value of folder-mode ingest.

   AUGMENT mode required — Parser F refuses to run when `_hq/data/entities.json` doesn't exist (random files alone don't seed a viable workspace; the user should run onboarding first, then ingest).

6. **Generic fallback (structured-but-unrecognized):** None of the above matched cleanly. Source has SOME structured signal (a stray entities.json, partial registry files, scattered project folders without the v1.x / v2.x markers) but doesn't fit a known shape. Route to **Parser D** for best-effort extraction. Low confidence output; flagged heavily in INGEST_REPORT. Parser D is the LAST resort — Parser F handles the more common "random folder of documents" case.

**Ambiguity handling:** If two shapes match (e.g., both v1.x and custom-markdown signals present), ask the CEO which one it is. Show a 2-line summary of each interpretation and let them pick. Default choice is the shape with the most signals.

**Parser F vs Parser D distinction (v2.14.20+):** Parser F is for pure document folders (employee files / 1:1 notes / contracts / decks — content-bearing files, no Command Room registry artifacts at all). Parser D is for partial-registry structured-but-unrecognized shapes (someone's hand-built attempt at a workspace that doesn't match v1.x / v2.x / custom-markdown signals). When in doubt, lean Parser F — the document-filing path is more useful day-to-day; Parser D is rare.

Once the shape is detected, announce it to the CEO in PLAIN labels — never the internal shape names or version numbers. Map: v1.x/v2.x plugin workspace → "your older Command Room workspace"; custom markdown → "your folder of notes"; ChatGPT export → "your ChatGPT export"; document folder → "your folder of documents". Announce: *"Found [your older Command Room workspace / your folder of documents / your ChatGPT export] at [path]. I'll pull it into your new Command Room — your originals stay where they are, untouched. About a minute."*

Wait for explicit confirmation ("yes" / "go" / "proceed"). If no, exit without writing.

### Phase 1.5: The off-limits wall can be read (hard gate, cr1#1577)

**Off limits and personal, before any write about a person (cr1#1577).** Before Phase 2 writes anything, render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "import_wall:screen_import", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that (on a seat whose files are local the same call runs in this shell, `screen_import("<WORKSPACE>")`). With no items it only checks that the two lists the owner sets can be read: the people kept off limits and the people on the personal lane. `result.stop` true, or `ok` false: say `result.line`; when the door refused the call there is no `line`, so say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", write nothing at all, and end the run. Ask the owner nothing about who is off limits: the lists are the owner's to set, never this skill's to ask about.

### Phase 2: Size gate, then backup source

**Size gate (v2.7.4+ — runs BEFORE the backup copy, not after).** Count the source folder's files and total bytes first. If the count exceeds **500 files** OR total bytes exceeds **500 MB** (whichever hits first), pause and ask the CEO before copying anything:

> *"That folder is big — [N] files / [S] MB. Pulling all of it at once can sometimes stall. Want me to: (a) go through everything now (slower, more risk it gets interrupted), (b) just pull the files you've actually touched in the last year (faster, safer, catches what matters), or (c) point me at a smaller subfolder?"*

Default recommendation is (b). If the CEO picks (b), restrict BOTH the backup below AND the Phase 5 discovery pass to files with `mtime ≥ now - 365d`. If (c), ask for the narrower path and re-run Phase 1 from the new root. Gating before the copy is the point — a 500 MB folder must not get fully backed up before the CEO has chosen a scope.

Then copy the (scoped) source folder tree into `_archive/ingest_source_YYYY-MM-DD/` (today's date). Include every in-scope file — even ones the parser won't read — because the CEO may want to reference them later. This backup is a copy of the owner's own folder, kept in the archive: it is not the book, nothing that reads the book reads it (Phase 5 skips `_archive/`), and the screens below decide what enters the book (cr1#1577).

Write `_archive/ingest_source_YYYY-MM-DD/.ingest-marker` with:
- `source_path` (the path the CEO pointed at)
- `detected_shape` (v1.x / v2.x / custom-markdown / generic)
- `target_version` (current plugin version, e.g., 2.5.0)
- `timestamp`
- `ingester_version` (plugin version)

### Phase 3: Route to parser per shape

Dispatch to the correct parser based on detection:

| Detected shape | Parser | Reference file | Default mode |
|---|---|---|---|
| v1.x plugin (v1.4 / v1.7 / v1.8 — markdown registries, no `data/` folder) | **Parser A** | `references/v1x-parser.md` | BOOTSTRAP or AUGMENT |
| v2.x plugin (v2.0 / v2.1 — JSON registries with legacy org `type` field) | **Parser B** | `references/v2x-parser.md` | BOOTSTRAP or AUGMENT |
| Custom markdown (pre-plugin hand-built, section-nested PEOPLE, no DECISION_LOG, etc.) | **Parser C** | `references/custom-markdown-parser.md` | BOOTSTRAP or AUGMENT |
| OpenAI ChatGPT export (unzipped folder with `conversations.json` + `user.json` + `chat.html`) | **Parser E** | `references/openai-export-parser.md` | BOOTSTRAP or AUGMENT |
| Random folder of documents (v2.14.20+ — folder-mode; absorbs former `context-ingestion`) | **Parser F** | `references/folder-mode-parser.md` | AUGMENT only — refuses BOOTSTRAP |
| Generic structured-but-unrecognized fallback | **Parser D** | `references/generic-fallback-parser.md` | BOOTSTRAP or AUGMENT |

Each parser produces three in-memory collections: **orgs[]**, **people[]**, **threads[]**, **events[]**, **aliases[]**. These flow into Phase 4 writes.

Each parser also runs the **connector-assisted inference pass** — for every org minted, probe connected Gmail / Calendar / Slack / Drive to populate `domains[]`, `slack_workspace_ids[]`, detect `parent_org_id` relationships, and refine `scope` + `relationship_type` + `is_primary_focus`. Inference rules are inline in THIS file — see the "Connector-Assisted Org Tree Inference (shared)" section below. This amplifies whatever the parser extracted; it does not replace it.

### Phase 3.5: Parse Completeness Check (hard gate)

Before any JSON is written, verify the parser didn't silently drop entries. This is the fix for the v2.7.5-era Parser C under-extraction bug (see references/HISTORY.md in the staging repo).

**Procedure — run for each structured registry the parser consumed:**

1. **PEOPLE.md heading audit.**
   - Count `^### ` entries in source PEOPLE.md (excluding any section explicitly marked skip in the parser's section handling table — e.g., "Data Gaps & Backfill Needed" in Parser C).
   - Compare to `len(people[])` returned by the parser.
   - If counts differ → abort Phase 4 write. Dump to `INGEST_REPORT.md`:
     - Every `###` heading found in source (with line numbers).
     - Every person record produced by parser (with `canonical_name`).
     - A diff showing which source headings have no matching person record.
   - Prompt the CEO: *"I pulled in N of M people from your records — looks like [list] didn't come through. Want me to (a) try again, (b) go ahead and flag the missing names so you can add them later, or (c) stop here?"*

2. **MASTER_TRACKER row audit.**
   - Count project/thread rows across all stage tables in source MASTER_TRACKER.md.
   - Compare to `len(threads[])`. Same diff + abort behavior on mismatch.

3. **ALIASES.md row audit (if present).**
   - Count table rows across all three alias tables (People / Projects / Orgs).
   - Compare to `len(aliases[])` from parser. Soft-warn on mismatch (some aliases legitimately unresolve — see Parser A P3); only hard-abort if delta > 25%.

4. **SESSION_NOTES session-boundary audit.**
   - For each project's SESSION_NOTES file, count `^## YYYY-MM-DD` or `^## Session NN` headings.
   - Compare to count of events with that primary_thread_id and a ts matching a session boundary date.
   - Soft-warn on mismatch; sessions can legitimately produce 0 events if they contain only narrative. Don't hard-abort.

**Output:** either a clean "Parse completeness verified — N people, M threads, P aliases, Q events" log line, or a hard-abort with the diff prompt above. Never silently write incomplete data.

**Off limits and personal, before any write about a person (cr1#1577).** An abort's diff names people. Before it is written, build `{"items": {"notes": [<each heading and record name the diff would list>]}}`, land it as ONE text with `plan write` at rel `_hq/.system/import/screen_items.json` (the read door caps what an argument may carry, and an import is bigger, so the items travel by that rel), render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "import_wall:screen_import", "args": {"workspace_root": "<WS>", "items_rel": "_hq/.system/import/screen_items.json"}}'`, paste what it prints and run that, then take the landed file away with `plan remove` (`{"rel": "_hq/.system/import/screen_items.json"}`) whatever the answer: it holds the items before the screen. List only what comes back, with `result.line` beside it. `result.stop` true, or `ok` false: write no diff at all, say `result.line`; when the door refused the call there is no `line`, so say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", and end the run.

### Phase 3.8: Leave out who is off limits or personal (hard gate, cr1#1577)

**Off limits and personal, before any write about a person (cr1#1577).** The owner keeps some people off limits and some on the personal lane; nothing about them enters the book through an import, and the reply names none of them. After Phase 3.5 has checked the parse against the source, and before Phase 3.9 or any write, build `{"items": {"orgs": [...], "people": [...], "threads": [...], "events": [...], "aliases": [...]}}`, the parser's five collections whole, as they would be written; land it as ONE text with `plan write` at rel `_hq/.system/import/screen_items.json` (the read door caps what an argument may carry, and an import is bigger, so the items travel by that rel), render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "import_wall:screen_import", "args": {"workspace_root": "<WS>", "items_rel": "_hq/.system/import/screen_items.json", "same_ids": false}}'`, paste what it prints and run that, then take the landed file away with `plan remove` (`{"rel": "_hq/.system/import/screen_items.json"}`) whatever the answer: it holds the items before the screen. Set `"same_ids": true` when the source is an older workspace of this same book (Parsers A and B): its ids are the book's, so an id alone walls. On a seat whose files are local the same call runs in this shell, `screen_import("<WORKSPACE>", {"orgs": orgs, "people": people, "threads": threads, "events": events, "aliases": aliases}, same_ids=<as above>)`.

- **`result.stop` true, or `ok` false:** the wall could not be read, or the items could not be checked. Say `result.line`; when the door refused the call there is no `line`, so say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", write nothing (no snapshot, no record, no event, no spelling, no report), and end the run.
- **Otherwise write only what comes back:** the five collections ARE `result.items` from here to the end of the run. Phase 4's records, events, alias rows and person spellings, the connector inference, and Phase 9's counts come from those and nothing else. Never write an item the screen left out, never put one back by hand, and never name a left-out person anywhere: not in a report line, a warning, a left-at-source row or the run summary.
- **The dedupe never lands on a walled person.** Before Phase 3.9, run Phase 4's AUGMENT match (email, then name, then alias) for each kept person. A match on an id in `result.walled_ids` means the screen and the dedupe disagree: write nothing, say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", and end the run. Those ids are never said or written; the append path and the record wall refuse an import row or spelling that links one in any case.
- **Keep `result.left_out`.** Every later screen in this run passes it as `"carried"`, so the run ends with one line. When the run's last screen's `result.line` is not empty, say it once in the run summary and put it under Warnings in the report, word for word. It names no one; add no name, count or hint to it.

The screen reads the same lists the rest of the product reads (the off-limits senders and the people they belong to, and the people marked personal); it asks the owner nothing and matches no topic.

### Phase 3.9: Snapshot the target substrate (hard gate — nothing writes before this)

Before ANY Phase 4 write, snapshot the target workspace's data directory:

1. Copy `_hq/data/` (entities.json, events.jsonl, aliases.json — every file present) to `_archive/pre-ingest-data_[ts]/` (ISO timestamp). If `_hq/data/` doesn't exist yet (BOOTSTRAP on a truly empty workspace), record that fact instead of copying — an empty snapshot is a valid snapshot.
2. Record the run header as the first undo-log line for this run, appended to `_hq/_ingest-undo.jsonl`:

```json
{"action":"run_start","ts":"<now>","mode":"AUGMENT|BOOTSTRAP","source_path":"<source>","snapshot":"_archive/pre-ingest-data_[ts]/","pre_ingest_max_seq":<highest seq in events.jsonl, or null>,"preexisting_data_files":["entities.json","events.jsonl"]}
```

This snapshot — not the source backup in `_archive/ingest_source_*` (which backs up the SOURCE folder, not the target) — is what Rollback and Undo restore from. The snapshot is archived, never deleted; retention follows the workspace archive policy.

### Phase 4: Write JSON sources (mode-aware — v2.14.20+)

Phase 4 writes only the collections Phase 3.8 handed back (cr1#1577); a run that skipped Phase 3.8 writes nothing here.

All writes use `shared/scripts/atomic_write.py` (`atomic_write_json` for JSON files, `atomic_append_jsonl` for events.jsonl) — consistent with every other writer in the plugin (v2.14.20 retired the last hand-rolled tmp+rename holdout — see references/HISTORY.md in the staging repo).

**BOOTSTRAP mode** (target workspace has no `_hq/data/entities.json` yet — fresh-install with prior data):

Write in order, each atomically:

1. `_hq/data/entities.json`: canonical schema shape per `shared/data-schemas/entities.schema.json`: `{version: 1, last_updated: <ingest_ts>, last_writer: "workspace-ingest", entities: {people: [...], projects: [...], orgs: [...], engagements: [...]}, workspace: {...}}`. Each person record leaves `aliases` out; step 3 saves them.
2. `_hq/data/events.jsonl` — one event per line, sorted by `ts` ascending then by parse order. Use `atomic_append_jsonl` even for the initial create.
3. `_hq/data/aliases.json`: start from `shared/data-schemas/seed/aliases.json` and add the `aliases[]` rows whose `canonical_id` is an org or a project. Then run **Person spellings** below.

Validate each against `shared/data-schemas/*.schema.json` per the renderer-style validator pattern. On validation failure: roll back (restore `_hq/data/` from the Phase 3.9 snapshot), abort with full error trace. No partial writes leak. Log each created file in `_ingest-undo.jsonl` with `"action":"data_create"` so undo knows these files did not pre-exist.

**AUGMENT mode** (target workspace has existing entities.json + events.jsonl — typical post-onboarding case):

For each parsed entity / event collection, perform an additive merge against the existing data:

1. **Read the existing entities.json** via the canonical path. Use `data["entities"]` if nested per schema; else top-level (back-compat per v2.14.17).
2. **Dedupe parsed entities against existing**. Match strategy by entity type:
   - **People:** match on `email` (primary key), then `canonical_name` (case-insensitive), then `aliases[]` membership. New person → append, leaving `aliases` out. Existing person → MERGE conservatively: union `affiliation_ids[]`, take latest non-empty `last_interaction`, preserve all other existing fields. Never overwrite a populated field with an empty one. Spellings are step 6, not this merge.
   - **Orgs:** match on `id` (canonical), then `domains[]` overlap (case-insensitive). New org → append. Existing → union `domains[]`, take latest `last_updated`.
   - **Projects (threads):** match on `id`, then `folder_name`, then `display_name` (case-insensitive). New project → append. Existing → union `stakeholder_person_ids[]`, take latest `last_activity`, preserve `status` and `stage` (don't overwrite from inferred lower-confidence values). (HYG1 note: this `last_activity` WRITE is legitimate and deliberately kept — ingest stamps the zero-event FLOOR for threads that have no event history yet, the DATA_CONTRACT carve-out. Ranking/display readers derive recency from events and use this stamp only as that floor.)
   - **Aliases:** key on `(raw, canonical_id)` tuple. For an org or project row, add new tuples to its tier and skip duplicates. A row with a `person_` id is step 6.
3. **Append new events** to events.jsonl. Match against existing events by `data.source_ref` first (if both have it), then by `(type, ts, primary_thread_id, data.title)` fingerprint. Skip duplicates. Use `atomic_append_jsonl` for the new events. After the batch, log the appended seq range in `_ingest-undo.jsonl`: `{"action":"events_append","first_seq":N,"last_seq":M,"count":K}` — a record of what this run added, never a licence to take it back out. Undo never removes entries from the activity log, whatever this range says (CONTRACT Rule 31); it restores the records from the Phase 3.9 snapshot and tells the CEO the imported entries stay.
4. **Bump the entities.json `version` field** (monotonic) and set `last_writer: "workspace-ingest"`, `last_updated: <ingest_ts>`. (Note: `last_writer` on a merged file means "last touched by", NOT "created by" — undo must never key on it.)
5. **Validate** the merged result against the schema before atomic-writing. On failure: roll back to pre-merge state (restore `_hq/data/` from the Phase 3.9 snapshot), abort.
6. **Save person spellings** once the merged `entities.json` is written: **Person spellings** below.

**Person spellings (both modes, cr1#824).** Every person spelling, from each parsed person's `aliases[]` and from the `aliases[]` rows with a `person_` id, is saved by the writer and never by hand: it writes `aliases.json` and the record together and holds back a name that is another person's own. One `plan run_writer` per person, naming `people_writer:door_update_person` with `{"add_aliases": ["<each spelling>"], "alias_evidence": "<the source file's name, no folder>", "person_id": "<id>", "source_skill": "workspace-ingest", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local, one call for the whole run: `add_person_aliases(workspace_root, [{"person_id": "<id>", "alias": "<spelling>"}, ...], source_skill="workspace-ingest", evidence="<the source file's name>")`). The evidence is the file name only: a full path is outside the workspace, the door refuses the call (`refused_path`) and nothing saves. On that refusal send the call again with the evidence as `imported file`. If it is refused again a spelling is the cause: leave that spelling out and count it as held. A row that comes back held was not saved, and it stops nothing else. A `name_on_file` row already has its one question open. Report the held count in the run summary.

**Idempotency:** re-running ingest on the same source folder is safe. Every parsed entity / event has a stable id or fingerprint; second run finds matches and skips. `_ingest-undo.jsonl` records what was added on each run so even if the source changes between runs, undo still works.

### Phase 5: File discovery

After the data substrate is safely written, walk the source folder tree and enumerate every file that is not a structured-registry file (registries were already consumed in Phase 3). For each file, capture:

- `source_path` (absolute)
- `relative_path` (from source root)
- `size_bytes`
- `mtime` + `ctime`
- `ext` (lowercase)
- `sha256`
- `parent_folder_name` (last folder before filename)
- `grandparent_folder_name` (two up)
- `text_preview` (first 500 chars if text-parseable; empty for binary)

Skip:
- Anything in `_archive/` or already in `.git/`
- Files ≥ 100 MB (flag in report, don't copy — CEO decides)
- Hidden files starting with `.` (except meaningful ones: `.claude-plugin/plugin.json`)
- OS clutter (`.DS_Store`, `Thumbs.db`, `desktop.ini`, `ehthumbs.db`)
- Files already consumed as registries in Phase 3 (tracked by the parser)

**Size gate — already applied.** The size gate ran BEFORE the Phase 2 backup; `files[]` arrives here already scoped to whatever the CEO chose there. Do not re-ask.

Produce an in-memory `files[]` array. No writes yet.

### Phase 6: File classification

For each discovered file, assign:

**File type** (pattern match on name, extension, folder, content):
- `session_notes` — name matches `SESSION_NOTES*`, `session-notes-*`, `notes-YYYY-MM-DD*`, or contains dated-entry headings
- `meeting_transcript` — name matches `*Granola*`, `*transcript*`, `*call-notes*`, or folder is `meetings/`, `granola/`, `calls/`
- `project_context` — name matches `PROJECT_CONTEXT*`, `PROJECT_BRAIN*`, `CONTEXT.md`, `README-project*`
- `deliverable` — extension in {.docx, .xlsx, .pptx, .pdf, .key, .numbers, .pages} AND folder hints at "deliverables", "outputs", "final", "shared"
- `intel` — folder in {`intel/`, `research/`, `clippings/`, `reading/`} OR filename contains `intel-`, `research-`, `clip-`
- `briefing` — folder in {`briefings/`, `audit-reports/`, `cleanups/`, `morning-briefings/`} OR filename matches briefing patterns
- `decision_doc` — filename contains `DECISION`, `decision-memo`, `strategy-memo`
- `voice_sample` — filename matches `VOICE_SAMPLES*`, `voice-sample-*` (deprecated in v2.7.1 but captured for historical reference)
- `loose_doc` — default for anything that doesn't match a specific category

**Project assignment** (which project folder does this file belong to):
- **High confidence (≥0.9):** file is already inside a folder whose name matches a canonical thread's `folder_name`. Copy destination: obvious.
- **Medium confidence (0.7–0.9):** file contents mention a thread's canonical_name or a key alias ≥3 times, AND the filename or folder name has weak association. Needs CEO confirmation in preview.
- **Low confidence (0.4–0.7):** single mention or weak signal. Leave it at its source (`action: leave`), unless the CEO names its project in the preview.
- **Unknown (<0.4):** no signal. Leave it at its source (`action: leave`).

**Destination path** (computed based on type + project assignment):

| type | destination pattern |
|---|---|
| session_notes | `[Project]/SESSION_NOTES_<folder name>.md`, or the older spelling that folder already holds: the `path` `session_notes_file:notes_file` returns (if one exists, append with dated header; if multiple historical files, concatenate chronologically) |
| meeting_transcript | `[Project]/meetings/[original_filename]` |
| project_context | `[Project]/PROJECT_CONTEXT.md` (if multiple, pick highest-mtime and stash others as `PROJECT_CONTEXT.archive-[ts].md`) |
| deliverable | `[Project]/deliverables/[original_filename]` |
| intel | `_hq/intel/[original_filename]` |
| briefing | `_hq/briefings/[original_filename]` |
| decision_doc | `[Project]/deliverables/memos/[original_filename]` if project known, else `_hq/memos/` |
| voice_sample | `_archive/voice-samples-historical/[original_filename]` (deprecated; preserved for reference only) |
| loose_doc + known project | `[Project]/_misc/[original_filename]` |
| loose_doc + unknown project | none: it stays at its source (`action: leave`) |

Produce an in-memory `migration_plan[]` with one row per file: `{source_path, dest_path, type, confidence, project_id, reason, action}` where `action ∈ {copy, leave, skip, conflict}` (`leave`: a file that matches no project stays at its source, cr1#1581).

### Phase 6.5: Registration gate (v3.16+)

**Off limits and personal, before any write about a person (cr1#1577).** File and folder names name people too. Before this gate asks about new project folders, before the Phase 7 preview is shown, and before any file is listed as left at its source, build `{"items": {"notes": [<each implied project name and each file name the buckets, the preview, the left-at-source rows or the report would show>]}}`, land it as ONE text with `plan write` at rel `_hq/.system/import/screen_items.json` (the read door caps what an argument may carry, and an import is bigger, so the items travel by that rel), render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "import_wall:screen_import", "args": {"workspace_root": "<WS>", "items_rel": "_hq/.system/import/screen_items.json", "carried": 0}}'`, paste what it prints and run that, then take the landed file away with `plan remove` (`{"rel": "_hq/.system/import/screen_items.json"}`) whatever the answer: it holds the items before the screen, with `"carried"` set to the last screen's `result.left_out`. Show and file only what comes back. A file whose name was left out, or whose implied project was, is held out of the whole migration: it stays at its source, nothing copies, merges or lists it, and it gets no `left_at_source` row. `result.stop` true, or `ok` false: copy nothing, say `result.line`; when the door refused the call there is no `line`, so say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", and end the run. Keep `result.left_out` for the next screen.

**Why this exists.** A destination of the form `[Project]/…` will *create that folder on disk as a side effect of the copy* even when no thread record exists for it. That is how orphan project folders appear — a folder full of deliverables that the substrate has no record of, invisible to every daily flow and to `go [project]`. Filing must never bring a project folder into existence without the thread that owns it.

For every `migration_plan[]` row whose `dest_path` is under a top-level `[Project]/` folder (i.e. NOT under `_hq/` or `_archive/`), confirm the destination project is **registered**: its `project_id` resolves to a thread in `entities.json`, OR the folder name exactly matches a thread `folder_name`. Then:

- **Registered →** file as planned.
- **Not registered, but a clear project name is implied** (high-confidence assignment to a name with no thread yet) → do **not** create the folder yourself (this skill is read-capable on the entity store only during its own Phase 4 writes; ad-hoc thread creation mid-filing is out of scope). Instead, in the Phase 7 preview, list these under a new bucket **"New project folders this would create"** and ask the CEO: *"[N] files want to go into projects I don't have a record of yet: [names]. Want me to set these up as real projects, or set them aside?"* On "set up" → hand the named threads to `workspace-manager` ("new project [name]") so they are registered + scaffolded the canonical way, THEN file. On "set aside" → those rows become `action: leave`: the files stay at their source.
- **Not registered and no clear project →** `action: leave`: the file stays at its source.

This keeps the existing contract (orchestrators don't write the entity store directly; `workspace-manager` owns thread creation — see PROJECT_MAPPING_RULES "Forbidden behaviors") while closing the silent-folder-creation hole. The integrity checker's `C10.orphan_folder` finding is the backstop that catches any orphan that still slips through.

### Phase 7: Migration preview + CEO confirmation

Present a compact summary to the CEO before any file is copied:

```
Here's what I'm planning to file:

Filing into your projects:               412 files
  - Session notes:                        14
  - Meeting transcripts:                  89
  - Deliverables (docs, decks, sheets):  203
  - Intel and briefings:                  72
  - Other docs going into project folders: 34

Staying where they are (no project yet): 18 files
  - Not sure which project they belong to: 12
  - Couldn't place at all:                  6

Skipping:                                  3 files
  - Too big to copy (over 100 MB):          2 (names in the report)
  - Format I don't know how to read:        1

Already filed differently:                 0 files

Your source folder stays exactly as it is. If you change your mind, say "undo migration" and I'll roll everything back.
Look good?
```

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary (parser names, shape labels, and version numbers are internal — the announcement uses the plain labels from Phase 1).
- Bad: "Found your v1.8 plugin workspace — routing to Parser B."
- Good: "Found your older Command Room workspace. I'll pull it into your new Command Room — your originals stay untouched."

Allow three responses:
- **"yes" / "proceed":** continue to Phase 8
- **"show what stays" / "show conflicts":** render the detailed file list for the named bucket, then re-prompt
- **"skip migration" / "data only":** skip Phase 8, write the report noting that file migration was declined, exit

If the CEO wants to reclassify a specific file before execution, accept "move [file] to [project]" or "leave [file]" (it stays at its source, `action: leave`) and update `migration_plan[]` accordingly.

### Phase 7.5: Smart merge for context-bearing docs (v2.7.4+)

**Off limits and personal, before any write about a person (cr1#1577).** A merge writes a document's words into a live file. Before any merge, build `{"items": {"documents": [{"ref": "<its row in migration_plan>", "text": "<its whole text>"}, ...]}}` with every context-bearing file, land it as ONE text with `plan write` at rel `_hq/.system/import/screen_items.json` (the read door caps what an argument may carry, and an import is bigger, so the items travel by that rel), render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "import_wall:screen_import", "args": {"workspace_root": "<WS>", "items_rel": "_hq/.system/import/screen_items.json", "carried": 0}}'`, paste what it prints and run that, then take the landed file away with `plan remove` (`{"rel": "_hq/.system/import/screen_items.json"}`) whatever the answer: it holds the items before the screen, with `"carried"` set to the last screen's `result.left_out`. Merge only what comes back: a document left out stays at its source and is not merged or copied, and nothing lists it. `result.stop` true, or `ok` false: merge and copy nothing, say `result.line`; when the door refused the call there is no `line`, so say "I could not check this import against the people you keep off limits or personal, so I stopped before writing anything.", and end the run. Keep `result.left_out`; its `line` is the run's line.

Before the generic copy loop runs in Phase 8, a dedicated merge pass runs for files classified as **context-bearing**: `session_notes`, `meeting_transcript`, `project_context`, `project_brain`, `decision_doc`.

**Rationale.** For these types, copy-as-separate-file produces clutter — three `PROJECT_CONTEXT` files in one project folder, or scattered meeting notes that should be consolidated. The value lives in the *content*, not the historical filenames.

**Pass logic:**

For each context-bearing file:
1. **Determine canonical target** — the canonical file that should own this content in the new workspace. E.g., `PROJECT_CONTEXT.md` for the project, `SESSION_NOTES_<folder name>.md` for session notes (render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "session_notes_file:notes_file", "args": {"workspace_root": "<WS>", "folder": "<the project folder>"}}'`, paste what it prints and run that; write to the `path` it returns and never rename a notes file the folder already holds; on `no_folder`, tell the owner the project has no folder yet and never create one), `[Project]/meetings/[YYYY-MM-DD_topic].md` for meeting transcripts.
2. **If canonical target does not yet exist:** copy the source file to the target path (action stays `copy`). Log normally.
3. **If canonical target DOES exist** (either from onboarding's Phase 4 build or a prior ingest pass): **merge, don't overwrite.**
   - For `SESSION_NOTES*.md`: append each source entry chronologically under a `## Ingested from [source filename] — [source mtime]` header. Preserve original ordering within the source.
   - For `PROJECT_CONTEXT.md` and `PROJECT_BRAIN.md`: append a `## Prior context (ingested [YYYY-MM-DD])` section at the bottom. Do not rewrite or re-order the existing content.
   - For `meeting_transcript`: route to `[Project]/meetings/` as usual but with filename `[YYYY-MM-DD]_[original-stem]_ingested.md` if a same-stem file already exists.
   - For `decision_doc`: append a `## Historical decision — ingested from [source]` section to the project's `DECISION_LOG.md` OR copy to `[Project]/deliverables/memos/` if no DECISION_LOG exists yet.
4. **Log the merge** in `_hq/_ingest-undo.jsonl` with `"action":"merge"` and both source + target paths, plus `"merged_section_header"` so undo can surgically strip the appended section.
5. **Remove the file from `migration_plan[]`** so Phase 8's copy loop doesn't re-process it.

**Important: Phase 7.5 is merge-only for context-bearing types.** Reference files (`intel`, `briefing`, `deliverable`, `loose_doc`, `voice_sample`) flow through Phase 8's copy loop unchanged — those are files, not context, and copy-as-separate is correct for them.

**After Phase 7.5 completes:** Phase 8 runs on the remaining (non-context-bearing) files and handles them with the existing copy / conflict / leave logic.

### Phase 8: Execute file migration (copies for non-context-bearing files)

For each row in `migration_plan[]` with `action == copy`:

1. Ensure destination folder exists (create recursively).
2. Check if destination file already exists.
   - If yes and `sha256` matches → skip silently (idempotent re-run).
   - If yes and `sha256` differs → rename the new file to `[stem].conflict-[YYYY-MM-DDTHHMMSS][ext]` and copy there. Log as conflict in `_ingest-undo.jsonl` and `INGEST_REPORT.md`.
3. Copy the file (never move).
4. Append one line to `_hq/_ingest-undo.jsonl`:

```json
{"ts":"2026-04-21T14:02:10Z","action":"copy","source":"/Users/.../old/foo.md","dest":"[Project]/meetings/foo.md","sha256":"abc...","size":12345,"confidence":0.92,"conflict":false}
```

5. If file type is `session_notes` and destination `SESSION_NOTES_<folder name>.md` (or the older spelling the folder already holds) already exists, append the source content under a dated header (`## Imported from [source_path] — ingested YYYY-MM-DD`) rather than overwriting.

For rows with `action == leave` (a file that matches no project, cr1#1581):

- Do not copy it anywhere. It stays where it is at the source; there is no holding folder and no Unfiled folder. (A file the off-limits screen held out is not a `leave` row at all: it gets no row, so nothing lists it.)
- Log one row in `_ingest-undo.jsonl`: `{"ts": "<now>", "action": "left_at_source", "source": "<source path>", "type": "<detected type>", "reason": "<low confidence | no project | set aside>", "candidates": [<candidate projects with confidence scores>]}`. That row is what lists the file for the Hub's "Documents with no project" pile (`doc_shelf.documents_with_no_project`; the pile is cr1#1584's). A later run that files the same source takes it off the list.

For rows with `action == skip`:

- Do not copy. Log reason in report only.

After all file operations complete, append one `onboarding_step` event to `events.jsonl`:

```json
{"ts": "<now>", "type": "onboarding_step", "source_skill": "workspace-ingest",
 "data": {"step": "file_migration_complete", "counts": {"copied": N, "left_at_source": N, "skipped": N, "conflicts": N}}}
```

### Phase 9: Write INGEST_REPORT + finish

Create `_hq/INGEST_REPORT.md` per the template in `references/ingest-report-template.md` (covers both data ingest and file migration). It names nothing a screen left out, and its Warnings carry the run's last screen `line` word for word (cr1#1577). Append one final `onboarding_step` event:

```json
{"ts": "<now>", "type": "onboarding_step", "source_skill": "workspace-ingest",
 "data": {"step": "ingest_complete", "source_shape": "<shape>", "counts": {...}}}
```

Say how many files matched no project and stayed where they are: *"18 files matched no project, so I left them where they are. Tell me where any of them belongs and I'll file it."*

Print the report summary and exit.

---

## Undo

On trigger: *"undo migration"*, *"undo ingest"*, *"roll back the migration"*, *"revert the ingest"*.

**The one rule: undo reverses ONLY what the undo log records this run as having done.** It never deletes anything based on a file attribute (an AUGMENT merge stamps `last_writer: "workspace-ingest"` on the user's pre-existing, merged substrate — a delete keyed on that attribute destroys their data). If there is no `run_start` line for the run being undone, refuse: *"I don't have a record of that run, so I won't guess at what to remove."*

1. Read `_hq/_ingest-undo.jsonl` in reverse order back to the run's `run_start` header line.
2. For each `copy` or `queue` row (a `queue` row is an older run's), delete the destination file (the source was never touched). A `left_at_source` row copied nothing, so there is nothing to delete.
3. For each `conflict` row, delete the `.conflict-[ts]` destination file.
4. For each `merge` row, open the target file and strip exactly the section under the logged `merged_section_header` (the rest of the file predates this run — leave it).
5. **Substrate, by mode (from the `run_start` header):**
   - **BOOTSTRAP** (header shows no pre-existing data files, `data_create` rows present): archive the created `_hq/data/` files to `_archive/ingest-undone-data_[ts]/`, then remove them from `_hq/data/`. Only files with a `data_create` row this run — nothing else.
   - **AUGMENT:** restore `entities.json` and `aliases.json` from the `run_start` header's Phase 3.9 snapshot. The activity log is never rewritten by hand and no entry is ever taken out of it, whatever the logged `events_append` seq range says — CONTRACT Rule 31 binds this step like every other. The ingested events STAY; say so plainly: *"I've restored your records to before the import. N imported history entries stay in the log — they're deduped, so re-importing won't double them."* (Before LEDGERFENCE1 this step told you to strip the appended range back out when nothing had been written since. That was a direct edit of an append-only file and it is gone; the records are what the undo restores, and the log keeps its own history of what happened.)
6. After all deletes, remove now-empty destination folders (project `meetings/`, `deliverables/`, `_misc/`, `_ingest-queue/` subfolders).
7. Move `_hq/INGEST_REPORT.md` to `_archive/ingest-undone-data_[ts]/` and rename `_hq/_ingest-undo.jsonl` → `_hq/_ingest-undo-reverted-[ts].jsonl` (preserve for audit).
8. Announce: *"All set — rolled everything back. Your original folder is untouched, and I kept a backup copy just in case. Whenever you want to try again, just say the word."*

---

## Parser contracts (shared across shapes)

All parsers (A/B/C/D/E/F) emit the same in-memory collections with the same field contracts — **orgs[]**, **people[]**, **threads[]**, **events[]**, **aliases[]**. Full JSON field examples for every collection: `references/parser-contracts.md`. The load-bearing contract:

- **orgs[]:** `scope` ∈ {holding, operating, division, brand, fund, vendor, other}. `relationship_type` ∈ {operating, partner, board, advisory, investment, client, portfolio_company, beneficiary, vendor, referral, other}. `is_primary_focus` confirmed in onboarding Phase 2c, not at parse time.
- **threads[]:** the `project_` prefix on `thread_id` is retained for schema stability per the plugin-level `references/ORG_AND_THREAD_MODEL.md`; user-facing vocabulary is "project" (not "thread").
- **events[]:** each event follows the v2.2 schema in `shared/data-schemas/events.schema.json`. Every parsed event carries: `primary_thread_id` (owning thread); `related_thread_ids[]` (secondary threads mentioned, empty unless the entry spans multiple projects); `classification_confidence` = 1.0 for historical data parsed from static markdown (ground truth), 0.95 for decisions parsed from PROJECT_BRAIN glossaries, 0.9 for entries with fuzzy text signals; `person_ids[]` resolved from names in the entry; `org_ids[]` = affiliation of primary thread; `source_skill` = `"workspace-ingest"`; DEPRECATED `project_id` mirror of `primary_thread_id` for back-compat readers.
- **aliases[]:** confidence bands — **1.0** explicit alias (parenthetical in name header, explicit "aka" / "also known as" phrase); **0.9** high-signal inference (email alias + name match, folder name vs display name); **0.7** weak inference (glossary mention, contextual usage).

---

## Connector-Assisted Org Tree Inference (shared)

Every parser calls this pass after seeding orgs from source. Signals:

- **Email domain clustering** from Gmail — cluster sent/received by domain; each dominant cluster = likely org. Cross-reference source-parsed org names.
- **Calendar attendee clustering** — recurring-attendee groups suggest team/org boundaries.
- **Slack workspace mapping** — each workspace = one org (usually).
- **Drive folder clustering** — top-level folders often mirror org names.
- **Email signatures** — role + org title per person → confirms affiliation.
- **Legal/billing addresses** in contracts — holding vs operating entity boundaries.

For each source-parsed org, enrich with:
- `domains[]`, `slack_workspace_ids[]` from signals
- `parent_org_id` — if domain hierarchy suggests nesting (e.g., `@acme.example.com` parent, `@acmerestaurant.example.com` child)
- `scope` refinement — upgrade from default `operating` to `holding` if child-org signals detected; downgrade to `vendor` if only appears in invoices/contracts
- `relationship_type` refinement — match signature evidence
- `inferred_from[]` — list signal types that contributed

Confidence:
- 3+ signal sources → high, write as-is
- 1–2 signals → medium, flag for Phase 2c confirmation in onboarding
- 0 signals → write what source said, flag as "no connector confirmation"

If no connectors are available (cold start), skip this pass — source-parsed values stand.

---

## Idempotency

Re-running on a workspace that already has `_hq/data/entities.json`:

1. **AUGMENT is the normal path** — an existing entities.json is the skill's stated primary use case, not a stop condition. Run the Phase 4 AUGMENT merge; the dedupe rules (stable ids / fingerprints / sha256 content-hash guard) make a same-source re-run a no-op. Announce what the dedupe found: *"Looks like most of this is already in — I added the N new items and skipped the rest."*

Re-running after partial failure (some files written, not others — detected via an undo log whose last run has a `run_start` header but no completion event):

1. Detect the mixed state → announce "Something didn't finish cleanly last time. Best move is to roll it back and try again — say 'undo migration' and I'll roll it back." Offer the Undo path (which restores from that run's Phase 3.9 snapshot) + exit without writing. This partial-failure state is the ONLY one that blocks a re-run.

---

## Rollback

Any phase failure after Phase 3.9 (snapshot):

1. Restore `_hq/data/` from the Phase 3.9 snapshot (`_archive/pre-ingest-data_[ts]/` — recorded in the run's `run_start` undo-log line). Never blanket-delete `_hq/data/**`: in AUGMENT mode those files hold the user's pre-existing substrate.
2. Delete only files the undo log records this run as having created (copies, an older run's queue files, `data_create` rows).
3. Source folder was never touched — no restore needed.
4. Move any partially-written `_hq/INGEST_REPORT.md` to `_archive/` rather than deleting.
5. Append failure details to `_hq/CONFLICTS.md` (create if needed).
6. Announce: *"Rolled it back. Your original folder is untouched, and I kept a backup just in case."*

A failure between Phase 2 and Phase 3.9 needs no data restore (nothing wrote yet). Phase 1 failures (source not found, detection ambiguous) exit cleanly without touching anything.

---

## What It Doesn't Do

- **Does not write anything about a person the owner keeps off limits or on the personal lane** (Phase 3.8): no record, fact, spelling, promise or entry, and the reply names none of them. Copied documents are filed as they are.
- **Does not modify the source folder.** Source stays pristine. Every file operation is a copy.
- **Does not move files.** Ever. Only copies. "Move" semantics belong to the CEO after they verify the migration.
- **Does not delete files.** The CEO decides if/when to delete the source folder after they're confident in the migration.
- **Does not silently overwrite.** Destination conflicts get `.conflict-[ts]` suffix and go in the report.
- **Does not touch cloud storage** (Dropbox, Google Drive, OneDrive) — NEXT RELEASE backlog item. Source must be local-filesystem accessible.
- Does not write views (`_hq/views/*`) — that's view-generation's job after ingest writes the JSON sources.
- Does not run automatically — invoked only by an explicit trigger phrase (directly, or via the ingest-context / file-documents alias skills).
- Does not re-ingest on repeat run — idempotent, detects existing state.
- Does not skip connector inference — always runs the enrichment pass (unless no connectors are available).
- Does not upgrade the plugin itself — that's the plugin update mechanism; this migrates customer data only.
- Does not ingest skill folders (`_hq/skills/**`) — skills are code, not entities.
- Does not guarantee perfect extraction — non-standard shapes drop to Parser D (generic) with warnings in INGEST_REPORT. Files that match no project stay at their source and are listed for review rather than being guessed.
- Does not write to `[Project]/PROJECT_CONTEXT.md` with invented content — only seeds from explicit source material (PROJECT_BRAIN.md, README-project.md). If no source exists, leaves PROJECT_CONTEXT.md unwritten for the CEO to fill in via onboarding Phase 2.

---

**End of workspace-ingest skill.** Parser details in `references/`.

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

> Underlying pipeline for two intents: extract context from a source + (optionally) copy source files into workspace project folders. Two thin alias skills route to focused subsets of this pipeline — use ingest-context if you want context only (no file copies), use file-documents if you want both context + file copies into projects. Use workspace-ingest directly only for ambiguous intent — when you say 'ingest folder [path]' and want the skill to detect what makes sense from the source content. Both layers copy-only (never moves or deletes), back up source folder first, write an undo log. Direct triggers (intent-ambiguous): 'ingest folder [path]', 'ingest this folder'. Default mode AUGMENT (existing workspace preserved); BOOTSTRAP mode only when workspace is empty. DOES NOT fire on focused triggers 'ingest context from [path]' (routes to ingest-context), 'file documents from [path]' (routes to file-documents), single-URL intake (intel-intake), or new-customer setup (command-room-onboarding).

## The Access preamble this file refers to

Propagated by `scripts/dev/propagate_access_preamble.py`; the canonical copy is in `shared/WORKSPACE_ACCESS.md`.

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
```
