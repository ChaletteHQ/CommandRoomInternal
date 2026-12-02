---
name: call-prep
surfaces: both
description: "Walk into a specific meeting already prepped. Fires on: 'prep me for my 2pm' (any time), 'prep me for the [name] call', 'quick prep me for my 3pm', 'prep the call', 'prep me for the board meeting', 'get me ready for [meeting]', '1:1 brief for [name]', 'meeting prep', plus 'tune call-prep'. Synthesizes calendar, email, Slack, meeting transcripts, and open commitments for every attendee into one scannable brief saved to the meetings folder and linked in chat — with learned per-meeting-type section weights applied. Does NOT fire on 'brief me on today' (morning-briefing — all meetings, summary only), 'process the call' (meeting-notes — post-meeting), 'prep for 1:1 with [direct report]' (team-intelligence), or speaking-engagement prep (memo-writer position paper). Owns the named forms above; cedes a bare `morning brief` to the app's own daily-brief route."
---

**Correction in passing (shared contract — `shared/CORRECTION_IN_PASSING.md`).** Before answering any turn, pass the user's message to `correction_turn.handle_correction_turn(workspace_root, text, skill="call-prep")`. When it returns a result, say its `receipt` in one clause inside your real answer and then answer the request — never instead of it, never as a question, never as a card. When it returns `None`, proceed exactly as you would have. The module applies the change, writes the correction to the store with `origin: asked`, and logs a `router_miss` when the complaint was about routing; you neither re-apply nor re-record any of that. When the turn is someone holding up a document and saying to make it like that, pass the document body as `document=<the text>` in the same call — that is the only path that banks a structural correction, and without it the shape they just showed you is lost. On a merged seat this call is a writer (cr1#518): write `{"text": "<the message, verbatim>"}` (with `"document"` beside it when there is one) as JSON into THIS SESSION'S OWN scratch on the host that runs the door, never under the workspace, then render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"workspace_root": "<WS>", "skill": "call-prep"}, "args_file": "<your scratch>/cr_correction_turn.json", "name": "correction_turn:handle_correction_turn"}'`, paste what it prints and run that; the envelope's `result` is the answer described above.

**Learned constraints, read BEFORE composing (SPEC_SURFACES2 §1).** Once the recipient is resolved and before you write a single line, load what they have already corrected:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"domain": <the draft domain as a string, or null>, "recipient_id": <the person id as a string, or null>, "workspace_root": "<WS>"}, "name": "morning_brief_helpers:prep_constraints"}'
```

The answer is `c`: `draft_constraints.load_draft_constraints(workspace_root, "call-prep", recipient_id=..., domain=...)`, read beside the data (MIGRATE3-MB). `c["lines"]` are CONSTRAINTS, not suggestions: obey each one. `c["override_block"]` is this skill's learned voice block and supersedes the `## Voice Block` below section by section. Anything the person has STATED in this request outranks all of it. When you have a draft, send the same line again with `"draft": "<the draft>"` added to its args before you show it: the answer's `draft` is the draft through `apply_draft_constraints`, and that is what actually holds the learned paragraph ceiling and drops the phrases they keep taking out. Do not skip this because the corrections log looks short: a recipient who cut two drafts down is the whole reason it exists.


**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here (when the run that started this prep already asked it, Hub Morning's prep part or Hub Work, use that answer and do not ask again, cr1#1808), and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## Deliverable Render Gate (GATE1 — MUST, v3.20.x; ONE GENERATOR v4.5.2 S1)

This skill produces a `.docx` brief deliverable. It MUST be produced through the canonical chokepoint — no exceptions:

- **ONE GENERATOR (v4.5.2 S1, fixes FINDINGS F-60; SPEC BRIEFMERGE 2026-08-08 made it literal):** this pipeline — five-block gathering → `prep_pipeline.assemble_prep_sections` → `make_brief` → `receipts.log_prep_receipt` — is THE prep generator, and since the Upcoming Meetings chat retired it is the ONLY one. The scheduled auto-prep is now the morning-brief fire's first leg (`references/orchestrator-morning-brief.md` Phase 2.95), and that leg INVOKES THIS FILE per meeting rather than carrying its own copy of the pipeline. There is no thinner scheduled variant and no second prose home to drift from. Depth differences come ONLY from the Standard/Deep setting, never from which path fired. Two arguments differ on the brief's prep leg: `generated_by="morning-brief"` and `fired_via` from the fire's run mode (`scheduled` / `catchup` on the scheduled fire, `manual` on a brief asked for in chat — morning-briefing Step 1b, cr1#600). On that path this skill also RETURNS `{"brief_path": <workspace-relative>, "sources": {"mail": "read"|"absent", …}}` to `prep_leg.run_prep_leg` — a DICT, always, and every source state is one bare token, never a sentence (it lands in append-only canonical state that no leak scan reads). See the mail-resolution rule under Connected Tools for what each state means and when to raise instead.
- **Render ONLY via `shared/scripts/brief_writer.py` `make_brief(brief_kind="call_prep", ...)`** (see the required call sequence below). That single call runs the output-contract gate (B3 — per-section depth floors), the voice-tell gate (B2), and the post-render leak scan, in that order, BEFORE the file is written. The brief is also where the forwardable-clean / no-provenance rules are enforced.
- **The file is BUILT in this session's scratch and LANDED in the workspace by the access layer (SPEC_NIGHTM2 §5, `shared/scripts/deliverables.py`).** The render call returns where the document is on the CUSTOMER'S OWN COMPUTER — the path you handed in, byte for byte, on a seat where the plugin and the folder share a filesystem, and the customer's own spelling on the merged seat. Link THAT RETURN and pass THAT to any receipt: never a path you re-derive or re-spell yourself, and never the landing's `landed_path`, which on a merged seat names the mount this run reads through and opens nothing on their machine. When you know the workspace folder's absolute path on their computer — a scheduled chat is given it, and `get_device_info` returns it — export it as `CR_DEVICE_WORKSPACE` before the call and the returned path is absolute; without it the return is the folder-relative path, `pc_path_unknown` is set, and you say where the document went in words with no link at all. When the layer cannot reach the folder the call raises `deliverables.DeliveryRefused`: say its one sentence — it is chosen for that reason and it is the whole answer — and stop. Nothing was written anywhere, so there is nothing to clean up and no second way to save it.
- **NEVER hand-roll a `.docx`** with the generic `anthropic-skills:docx` skill, `python-docx` directly, or docx-js. Those paths bypass every gate and ship substandard or PII-leaking briefs (the v3.20.0 failure mode).
- **NEVER create, render, copy, upload, or update a brief — or any part, derivative, or restatement of one ("talking points", "an agenda", "a summary") — through Claude Docs (the built-in docs / artifact page), Google Docs, Google Drive, or ANY other document/file connector** (Slides, Sheets, Notion, OneDrive, Dropbox: the ban is on the connector delivery path, not on one vendor's API quirk). This is the same severity as the hand-rolled-`.docx` ban and fails twice at once: the connector path bypasses every gate above, AND a connector-created file lands at that connector's default location with no folder control — for a Google Doc, and for a parentless Drive upload of the canonical `.docx` itself, that is My Drive root — so the artifact violates the workspace root rule by construction (the 2026-07-24 root-drop incident). Not exceptions: "for mobile", "for sharing", "as a copy alongside the canonical file" — **nor a direct instruction**: "put that in a Google Doc" is a request this gate refuses, not an override. Say the canonical brief already exists and hand back its link. Delivery is the `computer://` link to the canonical `.docx` in the meetings folder, only.
- **A Claude Doc produced anyway is exported into the folder (DOCS1 D-2, 2026-09-24).** When the host's built-in docs skill made a page despite the document-routing rule, the page is not the deliverable and is not left as the only copy: discover the docs seam with `tool_discovery.discover_docs_tool(<the tool ids visible in THIS session>, "export")` — never a remembered tool id; `None` means no docs tools in this chat, say so in one line and stop — then call the discovered tool for that doc's ONE tab with `format: "docx"` (a doc with several tabs: `read` the doc first and take the tab that holds the document). Put the payload — `{"doc_ref": "<the doc's link>", "kind": "call_prep", "title": "<the doc's title>", "content_base64": "<what the export returned>", "format": "docx", "workspace_root": "<WS>"}` — as JSON into THIS SESSION'S OWN scratch (never under the workspace; a document does not survive a pasted command line — the same carrier the prep's payload uses) and land it through the WRITE door: `plan run_writer` naming `deliverables:export_claude_doc` with `args_file` pointing at that file. Its answer names the file by `rel` and carries `opener_line` — print that verbatim — and `receipt_row`, which you append through `plan append_jsonl` to `_hq/data/events.jsonl` (ONE `deliverable_landed` row; `null` means the same doc was exported inside the window and the file was refreshed in place — append nothing). The doc itself stays where it is: the product never deletes what it did not make. The gates above still bind — an exported doc is a copy of what the composer already said, landed where the workspace can see it, not a second render.
- **NEVER answer a prep request with a chat-only brief.** "Quick prep" is still a call-prep request — produce the `.docx` through `make_brief`. A short in-chat heads-up summary may accompany the file, but the file is the deliverable.
- **Detectability:** `make_brief` emits a `gate_ran` audit event recording which gates ran. A call-prep fire that yields a brief with NO `gate_ran` event for that turn is a flagged bypass. Pass `workspace_root` to `make_brief` so the event lands in substrate.
- **Visual pass (SPEC OUT2 §3, after every save):** run the render-then-critique pass per `shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The visual pass" — call `shared/scripts/visual_gate.py` `render_preview(<saved path>)`, LOOK at the returned page images against the 7-item checklist (orphaned heading at a page break · empty/placeholder tile · table overflow/wrap damage · cramped spacing · header/footer intact · brand palette applied · chart unreadable / overplotted), fix the sections payload + re-save AT MOST ONCE, then log `visual_gate.log_visual_gate(WORKSPACE_ROOT, doc, rendered, findings, fixed)` either way. `None` from the ladder = no renderer on this machine — log `rendered: false` with a `skipped_reason` and proceed exactly as before (warn-only forever: a finding never refuses a save, and the pass never loops).

If anything below seems to contradict this gate, THIS GATE WINS.

## Skill Boundary (v2.1)

- **Use call-prep for:** deep single-meeting prep. Pulls every available context source for one specific meeting happening today or soon. Output is a structured brief — **2-4 pages, 800-1500 words, every section substantive**. Skinny output (1-page stub, 1-bullet talking points, generic relationship context) is the failure mode call-prep was built to prevent. See "Brief Format — required content depth" below.
- **Use `morning-briefing` for:** the top-of-day all-meetings digest. One-liner per meeting, no deep prep. Fires 7:30am as a scheduled task.
- **Use `meeting-notes` for:** after the meeting — processes the transcript into decisions, commitments, action items.
- **Pair pattern:** morning-briefing surfaces that you have the meeting → call-prep deep-dives on it → meeting-notes closes the loop after. Three skills, three phases of the same meeting.

## Personification Contract (v3.13.8.4+)

Before composing the .docx brief, read `shared/PERSONIFICATION.md` and call `shared/scripts/personification.py::get_brain_name(workspace_root)`. The brief's cover line (replacing the prior `"Call Prep — [Project] — [Date]"` template) uses the shape:

```
Call Prep · {Project} · {Date}
Prepared by {brain_name} for {first_name}
```

where `{first_name}` comes from `entities.json` `workspace.user_first_name` and `{brain_name}` defaults to `"Penelope"`. No additional name references inside the body — keep it formal and substantive, the cover line carries the personification.

## Writer Contract

This skill reads from the declared mail backend, Calendar, the declared chat backend, and Granola to build the brief. Every connector read emits corresponding events to `events.jsonl` per `shared/PASSIVE_CAPTURE.md` using the v2.2 shape (`primary_thread_id` + `related_thread_ids[]` + `classification_confidence` + `org_ids[]` + `source_ref_hash` for dedup). Capture happens silently as a side-effect of building the brief — the CEO sees only the brief, but memory accumulates. Classification follows the unified confidence-band routing: ≥0.75 auto-tag, 0.40–0.75 tag provisionally + silent queue for Pass 8, <0.40 tag as unclassified. **Never asks the CEO a classification question mid-prep** — if confidence is low on which project the meeting belongs to, pick the best-guess primary and log for later review.

## Coaching handoff (SPEC COACH1 §4.6) — check this BEFORE building

Some workspaces run the Business Coach Pack. On those, a meeting whose counterpart is a coaching client or a coaching cohort gets a prep built by the pack's own skill, off the client's arc — not this brief. The check is the `coaching` part of the one read call for the meeting's context (cr1#1808, below): judge it first, before building anything else and before any connector read for the meeting. The context call is asked, and its `coaching` part judged, BEFORE the batch of connector reads under Connected Tools, so on a coaching workspace no mail, chat or transcript read goes out for a meeting the pack prepares before the hand-over answer. Do not run it again on its own. Only when that one call itself answers `ok: false` is it asked alone, this line, as the first of the nine:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"attendee_person_ids": [<the resolved attendee ids>], "title": "<the calendar title>", "workspace_root": "<WS>"}, "name": "morning_brief_helpers:coaching_handoff"}'
```

The answer is `handoff`: `coach_state.coaching_handoff_for_meeting`, asked beside the data (MIGRATE3-MB); on every other workspace it is `defer: false`.

- **`handoff["defer"] is True`** → say one line naming the engagement (`handoff["name"]`), hand off to `coach-session-prep`, and **stop**. Do not also build a call-prep brief; two prep documents for one meeting is the failure this handoff exists to prevent.
- **`handoff["defer"] is False`** → proceed with this skill exactly as before. That is the answer on every non-coach workspace (the pack absent or `workspace.coach.enabled` false), and it is also the answer when the substrate is genuinely ambiguous — two cohorts that fit the same attendee set, or two coaching engagements on one meeting. In the ambiguous case `handoff["reason"]` says so; surface it as a one-line note in the brief so the coach can name the engagement, and keep building.

**This is a declared handoff, not a trigger fight.** `call-prep` keeps its entire trigger family — every phrase it owns today it still owns. The pack's prep skill names its own subject explicitly in every trigger and carries DOES NOT FIRE clauses against this skill (the named-subject pattern: a layered skill stays out of the general skill's way by naming its subject, never by competing for a generic phrase). The affirmative deferral above is the other half, so a coach who says "prep me for my 2pm" — a phrase this skill owns and always will — still lands on the coaching prep without having to phrase anything carefully.

The decision is a substrate question answered in code, never a routing judgment made here: `coach_state.coaching_handoff_for_meeting` resolves the meeting against the cohort ROSTERS (and the coaching threads), and refuses to defer unless the answer is unambiguous. Do not re-derive it from attendee names in prose.

## Project resolution

The meeting's project is its `primary_thread_id` (schema field — the identifier is stable, the vocabulary is "project"). Call-prep resolves this by:
1. Match calendar event → past meeting event (via `source_ref_hash`) → its `primary_thread_id`.
2. If no prior event, infer from attendees' `org_ids[]` + `primary_org_id` + recent projects involving that org (most specific operating child wins).
3. If multiple projects match, include the top match in the brief header and list the runners-up as "Related projects" so the CEO can cross-reference.

The brief header displays the project's canonical org (primary focus first, holding/child if relevant) per `morning-briefing` Step 4 layout rules.

## One read call for the meeting's context (cr1#1808)

Once the attendees are resolved and the project is known (above), ask every read this prep needs about the meeting in ONE call through the read door, never one by one, and BEFORE any connector read (the coaching handoff above says why):

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"attendee_names": [<each attendee name, alias spellings included>], "attendee_person_ids": [<the attendees resolved person_ids>], "craft_context": "<the meeting title and purpose>", "date_iso": "<the occurrence date, YYYY-MM-DD>", "domain": <the draft domain as a string, or null>, "meeting_id": "<the calendar event id>", "primary_thread_id": "<primary_thread_id, or null>", "recipient_id": <the person id as a string, or null>, "title": "<the meeting title>", "user_person_id": "<the primary user id>", "workspace_root": "<WS>"}, "name": "morning_brief_helpers:call_prep_context"}'
```

Its answer holds nine parts, each EXACTLY what that question's own line below answers when asked alone: `constraints` (the learned constraints), `coaching` (the coaching handoff), `threads` (the canonical thread payload), `craft` (how the attendees work; it leaves out the people the payload's `people_craft` already carries, as the craft section says), `brief_path` (step 1 of the call sequence), `fact_closes` (step 2), `carried` (the last meeting page's points), `attached` (what the owner attached) and `owed` (the Owed rows). Take each answer from its part and do not ask that line again: the lines in the sections below are the shapes of the same answers. A part that reads `{"error": ...}` is that line's `ok: false`, and is treated exactly as that section says; it changes no other part. **If this call itself answers `ok: false`** (a timeout, a refusal, or the door's own `helper_failed`), it gave no part at all: ask each of the nine lines below on its own, as before, and build the prep from those answers. A refused context call never means a prep with no context. The writers (`brief_writer:make_brief_from_json`, `receipts:log_prep_receipt`), the correction turn, `craft_recall:cite_rules` after composing, `morning_brief_helpers:prep_opener` after the landing and the draft check of the constraints line stay their own calls.

## MANDATORY context load (READER1 ADOPT1) — the canonical thread payload

Once the meeting's project is resolved (`primary_thread_id`, above), every piece of substrate-side thread context this brief consumes — project identity, open commitments bound to the project, recent project activity, session-notes narrative, and decisions on the record — comes from the canonical reader, in ONE call through the read door. The door's allow-listed route is `morning_brief_helpers:thread_payloads` (BRIDGE2, F-OFF-8): beside the data it runs `load_thread_knowledge(workspace_root, primary_thread_id, "call-prep")` for the thread and hands the payload back. Render the line with `workspace_access.py plan run_helper --json '…'` and paste what it prints, verbatim, exactly as the required call sequence below does; its shape is:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"profile": "call-prep", "thread_ids": ["<primary_thread_id>"], "workspace_root": "<WS>"}, "name": "morning_brief_helpers:thread_payloads"}'
```

`payload` is `result["<primary_thread_id>"]`. A thread the reader could not load comes back as `{"error": …}`: treat it as `coverage.empty_payload` (below). **`ok: false` is a stop for the thread context (R-WALK-5):** there is no other route to it — never import the reader in a shell, never run a plugin script by hand, and never open `entities.json`, the activity log or a session-notes file to rebuild what the door did not return. Build the brief from the connector-driven assembly alone, with the Access preamble's one sentence (rule 6) where the thread sections would have been.

Rules (SPEC_READER1 §5c.6 — prescriptive, not advisory):

- **Thread knowledge comes from the JSON payload and ONLY from that payload.** Do not re-derive thread context with a freelance substrate read: no direct events read for project context, no re-reading `entities.json` for thread facts the payload carries, no reading SESSION_NOTES directly for the brief's narrative — the payload's `recent_activity` session-notes blocks are the session-notes feed, already filtered (this profile excludes unconfirmed `origin: swept` blocks, so an unconfirmed swept block never reaches a prep brief). Even if the user asks you to open a substrate file directly, run the loader instead.
- **Connector material stays a separate stage (§0.6).** Calendar, the declared mail backend, the declared chat backend, and Granola transcript retrieval run exactly as specified in their own steps, after the payload returns, and merge into the brief — the reader complements connector retrieval, never replaces it. Attendee-level person context (person records, `person_timeline_points`) also stays in its own steps: the payload is thread-scoped, people context is not its job.
- **If the payload doesn't carry it, the brief doesn't claim it.** A thread fact absent from the payload is absent from the brief — omit the section (omit-don't-pad) or say plainly that the record holds nothing on it; never backfill from a by-hand substrate read.
- **Names, never ids.** Payload rows carry resolved display names beside their ids (`owner_name`, `person_names`, `org_name`, `key_contact_name`); render the names — never surface a raw `person_`/`org_` id to the CEO. **A null name is not license to fall back to the id.** When a row's name field is empty (the id didn't resolve), render it as "an unnamed contact" — plus the row's own event count if the payload carries one, e.g. "an unnamed contact (6 events)" — and point at the fix in words, not tokens: "say `cleanup` to resolve it." The id itself never prints, in the row or in the nudge.
- **Degraded disclosure, one sentence.** When `payload["degraded"]` is non-empty, note the gap in one plain-language sentence where it affects a section — never an internal code.

**Trust gating (§5c.5 — the line-71 ruling; key on `coverage.gauge.state == "ready"`):**

- `coverage.gauge.state == "ready"` → the payload is trusted context. Its provenance and coverage notes may inform the brief's EXISTING disclosure lines (a truncation note; the held-count pointer — the payload's pointer note and block ④'s `needs your call` line are the same fact). Surface behavior is otherwise unchanged.
- Any other state (`not_ready`, `unmeasured`) → build the brief directly, exactly as specified, with NO coverage apparatus: no gauge language, no coverage line, no ask-first question, no mention of measurement state — in the document or in chat. Until R3's backfill lands, coverage disclosure activates only on gauge-READY threads.
- `coverage.empty_payload` true → the substrate holds nothing reachable for this thread. Do NOT fabricate thread context: omit the substrate-fed sections and build the brief from the connector-driven assembly alone (calendar, mail, chat, transcripts — those run regardless). Never render thread context the payload did not supply.

### Craft: how the attendees work, and how you run the call (cr1#397, cr1#1391)

A craft file is how a person or a business does a kind of work, as numbered rules. Call prep reads every scope for the attendees. The `"call-prep"` payload already carries the thread's: `sections.craft` holds the thread's own and its business's files, `sections.people_craft` the files of the people on the thread. Make this call on EVERY prep, through the read door, one call: with every resolved attendee who is not among those people (`"subject_ids": []` when none), and `context` set to the meeting's title and purpose in a few words. The same call returns your own run-a-meeting method first, on every call, and your own win-business method too when the context says it is a sales, prospect, pitch or fundraising call:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"context": "<the meeting title and purpose>", "subject_ids": ["<attendee person id>", "<attendee person id>"], "task": "call-prep", "workspace_root": "<WS>"}, "name": "craft_recall:craft_for_task"}'
```

Each file in `result.files` carries its scope, its status and its numbered rules; each rule has its own words (`text`) and a `cite_id`. Only confirmed files come back, and the owner's own proposed ones.

- **Use a rule where it changes the prep:** a talking point, a question to ask, the order of the decide block. A rule is method about how someone works, never a fact about the meeting, and it is never quoted inside the brief: the brief is forwardable.
- **Cite every rule the prep used, from the helper, never by hand.** Pass the `cite_id` of each rule used:

  ```bash
  python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"cite_ids": ["<cite_id>", "<cite_id>"], "workspace_root": "<WS>"}, "name": "craft_recall:cite_rules"}'
  ```

  Each line in `result.lines` is one bullet of the chat `Sources:` section, after the record links, pasted verbatim (for example `"When the liability cap is open, they redline the cap first, because the cap sets the rest of the risk", per how Sam Sample reviews (R3, confirmed Oct)`). The lines are not a source family and not links, and they never go into the brief's own Sources line (PREPSRC1 derives that one). An id in `result.refused` is not cited.
- **No craft, no mention.** When neither section is in the payload and the helper returns no file, or the prep used no rule, the turn says nothing about craft: no line, no "no method on file".

---

# Call Prep

**For:** CEOs in 5-10 meetings a day who need to walk in prepared without spending 20 minutes digging.

## First-Run Personalization (SPEC FRP1)

This skill adopts the First-Run Personalization Protocol (`shared/FIRST_RUN_PROTOCOL.md`). Both
decisions are **show-then-tune (STT)** — the brief is produced first, then one-tap changes are
offered. Read config through `get_config` — never the raw file. When the run that started this prep already holds this answer (Hub Morning's prep part asks it once for every meeting, cr1#1808), use it and do not ask again.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "morning_brief_helpers:call_prep_config"}'
```

The answer is `{config, configured, defaults}` (MIGRATE3-MB): `cfg` is `config`, which is `get_config(workspace_root, "call-prep", DEFAULTS)` read beside the data; `configured` is `is_configured`; and `defaults` is `DEFAULTS`, the two knobs with ONE home in `morning_brief_helpers.CALL_PREP_DEFAULTS`: `depth` is `standard` (the canonical substantive brief) or `deep` (the extended dossier), and `auto_fire` is `24h` (24h before the meeting), `morning_of` or `off`. **Every settings WRITE goes through the write door, never a shell:** the first-fire save is `plan run_writer` naming `skill_config_writer:save_skill_config` with `{"config": <the defaults from the answer>, "skill_name": "call-prep", "workspace_root": "<WS>"}`; the Tune mode's write is the same with `"is_reconfigure": true`; The Reset mode (table below) runs through the door too: `plan run_writer` naming `skill_config_writer:reset_skill_config` with `{"skill_name": "call-prep", "workspace_root": "<WS>"}` as its args (CFGRESET1, cr1#249); the raw `wipe_skill_config` stays off the write list because it takes a file name from the chat (MIGRATE3-MB fix round 2).

**Depth note (deliberate deviation from the catalog's "1-pager" label):** this skill's whole reason
to exist is preventing skinny 1-page briefs (see Skill Boundary + the GATE1 per-section depth
floors). So `standard` is NOT a 1-pager — it is the canonical 2–4 page brief `make_brief` already
enforces. `deep` adds the extended dossier sections (fuller relationship history, prior-meeting
arc, deeper open-thread context). The default never regresses below the enforced depth floor.

`auto_fire` is read by the `upcoming-meetings` scheduled orchestrator to decide when to
pre-generate a brief (`24h` before / `morning_of` / `off` = on-demand only). It never affects the
on-demand path — saying "prep me for X" always produces the brief regardless of this setting.

**Mode dispatch (4 modes):**

| Mode | Trigger | Behavior |
|---|---|---|
| **Detect** (default) | "prep me for…" | produce the brief with `cfg`. On the FIRST fire only (`not is_configured(...)`): `save_skill_config(workspace_root, "call-prep", DEFAULTS)` BEFORE rendering, then append the first-run footer after the brief link. |
| **Show settings** | "show call-prep settings" | render current config in plain English; no brief. |
| **Tune** | "tune call-prep" | pre-filled re-questionnaire OR freeform (table below) → `save_skill_config(..., is_reconfigure=True)` → re-produce the brief. |
| **Reset** | "reset call-prep to defaults" | `plan run_writer` naming `skill_config_writer:reset_skill_config` with `{"skill_name": "call-prep", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local: `reset_skill_config(workspace_root, "call-prep")`); say its `line` → next fire is a first-fire again. |

**The first-run block (footer — call-prep ends in a chat link to the .docx, not a widget):**

> *First time prepping you. I set 2 defaults: **standard depth** · **auto-prep 24 hours before
> each meeting**. Say "tune call prep" to change either, or just tell me ("go deep on prep" /
> "prep me the morning of").*

The footer renders exactly once ever (`is_configured` gate).

**Freeform tune (natural language → config):**

| User says | Config change |
|---|---|
| "go deep on prep" / "give me the full dossier" | `depth = deep` |
| "keep prep standard" / "shorter prep" | `depth = standard` |
| "prep me the morning of" | `auto_fire = morning_of` |
| "stop auto-prepping" / "only prep when I ask" | `auto_fire = off` |
| "auto-prep a day ahead" | `auto_fire = 24h` |

After applying: `save_skill_config(..., is_reconfigure=True)` + re-produce the brief + confirm in one line.

## What It Does

Generates a comprehensive meeting brief by pulling context from all your tools at once:

1. Finds the meeting on your Google Calendar
2. Extracts attendees, agenda, and timing
3. Pulls project context from the canonical thread payload (the MANDATORY context load above) — identity, recent project activity, and session-notes narrative — plus `PROJECT_CONTEXT` background. SESSION_NOTES are never read directly for thread narrative; the payload's blocks are the feed
4. Reads `entities.json` for relationship context on each attendee — how you know them, last interaction, key notes, open items (canonical people layer per `shared/PASSIVE_CAPTURE.md`; `_hq/PEOPLE.md` is still read as a legacy fallback if present)
5. Searches **the declared mail backend** for recent email threads with attendees — resolved in ONE call, `tool_discovery.discover_mail_search_tool(tools, declared=connector_config.declared_backend("email"))`, with `tool_discovery.discover_mail_thread_fetch_tool(tools, declared=connector_config.declared_backend("email"))` when a full thread is needed. The attendee scope is an INTENT, spelled with the adapter's own keys and compiled per provider by `connector_adapters/mail.py` — never a provider query operator, provider field, or URL host: `{"any_of": [{"from": "<attendee address>"}, {"to": "<attendee address>"}], "not_draft": true, "after": "<the last-touch date>"}`. Both directions are deliberate — mail the CEO SENT this attendee is half the delta. The adapter's vocabulary is a CLOSED set (`unread`, `in_inbox`, `in_sent`, `from_me`, `not_draft`, `from`, `to`, `subject`, `newer_than`, `after`, `message_id_lookup`, `any_of`) and a key outside it compiles to NOTHING — the search does not error, it silently widens. `since` is the near-miss to know about: it reads like a key, it appears in the adapter's own module docstring, and it is not compiled. Use `after`. `tool_id is None` means this prep has no mail: see the mail-resolution rule under Connected Tools.
6. Searches the declared chat backend for relevant conversations
7. Takes the open commitments tied to this project from the thread payload's `open_commitments` section — confirmed rows only (the profile's pointer split holds back unconfirmed extractions; its pointer note and block ④'s `needs your call` line are the same fact), each row carrying `seq` and its meeting/email `source_ref` (the profile's meeting-links flag); undated confirmed rows stay visible (F-44). (`_hq/MASTER_TRACKER.md` is still read as a legacy fallback if present)

   **7a. Subject-scoped when the project carries subjects (SPEC THREADANN1 §0 ruling 3).** After taking step 7's rows from the payload, narrow them to this meeting's subject (the payload rows carry `seq`, which is all the scoper keys on): `from thread_subjects import subjects_for, scope_events_to_subject; commitments = scope_events_to_subject(workspace_root, primary_thread_id, commitments, evidence={"attendee_org_ids": <the resolved attendees' org_ids>})`. A project the weekly cleanup job never annotated (`subjects_for` returns `[]`) passes `commitments` back UNCHANGED — same list, same order — so a workspace with no annotated project produces a BYTE-IDENTICAL brief to the pre-THREADANN1 build (the fence the acceptance pins). A project WITH subjects but no org match on this meeting's attendees also passes through unchanged — an unmatched meeting gets the full project's context rather than a wrong guess, the same "infer, never ask, floor never drops" posture THREADBIND1's write-time resolver takes, applied here to a read.
8. Retrieves notes for the last meeting with these people from the meeting-notes connector the owner set up (`tool_discovery.meeting_notes_tool`, cr1#1877 slice 3a; none set up: the meetings connector the plain `meeting notes` tool search loads, per the answer's `query`)
9. **Resolves the ONE file this meeting's brief lives in** via `prep_pipeline.resolve_prep_brief_path(workspace_root, meeting_id, title=…, date_iso=…)` — the slug is a pure function of the calendar event id (v4.5.2 S1, F-29b). If a brief for this meeting already exists, the regeneration **refreshes it in place**; a second differently-slugged file for the same meeting is a defect (`acme-bo-sample-session` vs `bo-sample` was one meeting).
10. Generates a structured brief with all the context you need, then **writes the per-brief receipt** -- ONE call, and **step 4 of the code block below IS this step: RUN IT ONCE.** Naming the same call twice is how one prep came to write two receipts (2026-09-20 walk, seq 18605 and 18607); the writer now refuses the duplicate, and this sentence is why it never gets asked twice. The call is `receipts.log_prep_receipt(workspace_root, meeting_id=…, slug=…, brief_path=…, generated_by="call-prep", fired_via="manual", refreshed=…, meeting_start=…, attendee_person_ids=[…])` — THE signal the morning brief's no-prep detection reads (F-29). A brief without its receipt gets flagged "no prep" tomorrow morning no matter how good it is, and one without `meeting_start` cannot be reused by tomorrow's fire (a recurring meeting's id is the same every week; the start is what makes this instance this instance). `attendee_person_ids` is the attendees' resolved person_ids, the same list step 2 passes; it files the prep under each person on the Hub's Record tab (cr1#1304). An unresolved attendee is left out.

### Brief save path (canonical — v2.12.6+, v2.14.32+ writer)

The brief saves to `_hq/meetings/` under the canonical filename produced by `shared/scripts/brief_path.get_brief_path()`. Do not hand-roll paths in this skill. Per `shared/CONTRACT.md` Rule 3, the prior `[Project]/meetings/` location (v2.10.8 - v2.12.5) didn't always resolve in Cowork's sandbox — users hit "folder cannot be found" on click.

**Required call sequence (v4.5.2 S1 — the ONE sequence both the on-demand ask and the morning brief's prep leg run; BRIEFMERGE removed the second copy that used to live in the retired `orchestrator-upcoming-meetings.md`). Every read goes through `run_helper`, every WRITE through `run_writer` — the write door (IDENT1 I-2, ruling R-RW2-3; Access preamble rule 8).** On 2026-09-22 the path question was refused at the read door, so a chat imported `brief_writer` and `receipts` straight into a shell and the prep's receipt went into the customer's history stamped with a session token instead of their name. **A writer imported in a shell is that failure.** The door is how the customer's name gets onto the row: `plan` puts the writer identity in front of the command, and a writer that cannot name the customer refuses in one sentence — that sentence is then the whole answer. Render each line with `workspace_access.py plan <verb> --json '…'` and paste what it prints, verbatim; the shapes are:

```bash
# 1. The ONE file this occurrence's brief lives in (a read; refresh-in-place, F-29b).
#    NEVER hand-roll a slug. Identity is the calendar event id.
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"date_iso": "<the occurrence date, YYYY-MM-DD>", "meeting_id": "<the calendar event id>", "title": "<the meeting title>", "workspace_root": "<WS>"}, "name": "prep_pipeline:resolve_prep_brief_path"}'

# 2. Before the Owed table: which open items the record already shows finished.
#    A READ (D-T2B-1): a typed prep never runs a close writer; nothing closes here.
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"only_person_ids": [<the attendees resolved person_ids>], "workspace_root": "<WS>"}, "name": "exit_doors:plan_fact_closes"}'

# 3. The brief, through the gated chokepoint. The payload - {"json_payload":
#    {"output_path": <step 1 path>, "brief_kind": "call_prep", "title", "subtitle",
#    "parts" (cr1#1632: the `parts` assemble_prep_sections answered, passed
#    through unchanged; the writer saves them beside the brief for the Hub),
#    "sections", "exec_header", "workspace_root": "<WS>"}} - is written as JSON
#    into THIS SESSION'S OWN scratch on the host that runs the door (never under
#    the workspace) and named by `args_file`, because a brief does not survive a
#    pasted command line. The answer names the file by `rel` and carries
#    `opener_line`.
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args_file": "<your scratch>/cr_prep_payload.json", "name": "brief_writer:make_brief_from_json"}'

# 4. The per-brief receipt - THIS IS STEP 10 ABOVE, not a second receipt. RUN IT
#    ONCE. `brief_path` is step 3's `rel`; `meeting_start` is the INSTANCE
#    discriminator (BRIEFFIX1 Item B).
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"attendee_person_ids": [<the attendees resolved person_ids>], "brief_path": "<rel from step 3>", "fired_via": "manual", "generated_by": "call-prep", "meeting_id": "<the calendar event id>", "meeting_start": "<the event start>", "refreshed": <refresh from step 1>, "slug": "<slug from step 1>", "workspace_root": "<WS>"}, "name": "receipts:log_prep_receipt"}'
```

Between steps 2 and 3, first ask what the owner's last meeting page with these people left (cr1#1632), a read: `python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"person_ids": [<the attendees resolved person_ids>], "workspace_root": "<WS>"}, "name": "hub_meeting:carried_points"}'`, and pass its `lines` unchanged as `carried=`. Then the five blocks are assembled by `prep_pipeline.assemble_prep_sections(walk_out_with=…, meeting_details=…, source_reads=…, operator_supplied=…, carried=…, …)` — pure composition in the plugin, no workspace read or write; it owns section order and rejects unsourced talking points (`PrepContractError`). PREPSRC1: the Sources line is DERIVED there, from consumption, never hand-listed — pass `source_reads` (the SAME per-source report this skill returns to the prep leg, `{"mail": "read"|"absent"|"failed"}`, KEYS BARE TOKENS: `session_notes`, never `session-notes`) and `operator_supplied=True` when the render consumed anything the CEO typed; a hand-built `{"heading": "Sources", …}` section raises `PrepContractError`. Every one of the four forms answers ONE envelope; `ok:false` is a stop — and `reason: writer_identity_required` means say the envelope's `line`, verbatim, as the whole answer.

**The call shapes, so nothing is looked up in the plugin source (MIGRATE3-MB fix round 1, walk finding F-T2-10).** Every argument each step takes and every answer field the next step reads is here.

What the owner attached to this meeting on the Hub (cr1#1632), and to earlier meetings with the same people, one read beside the data:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"meeting_id": "<the calendar event id>", "person_ids": [<the attendees resolved person_ids>], "workspace_root": "<WS>"}, "name": "meeting_attach:for_brief"}'
```

A non-null `section` goes into `assemble_prep_sections(extra_sections=[...])` exactly as it came back: never re-worded, never a link or a file the answer did not list, and nothing said about what it left out. A null `section` (nothing attached, or `ok: false`) adds nothing and is not mentioned.

The Owed rows for this meeting, a read beside the data (the open set lives on the customer's computer, never in this session):

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"todays_meetings": [{"attendee_names": [<each attendee name, alias spellings included>], "attendee_person_ids": [<the attendees resolved person_ids>], "meeting_id": "<the calendar event id>", "title": "<the meeting title>"}], "user_person_id": "<the primary user id>", "workspace_root": "<WS>"}, "name": "commitments_helpers:meeting_today_rows"}'
```

```text
The Owed table, in this session, pure plugin calls over the answers above
(no workspace read or write):
  rows      = <meeting_today_rows answer>["rows"]
              each row: commitment_id, title, kind, due, owner_id,
              counterparty_id, pending_review
  confirmed, pending = cru_match.split_pending_review(rows)
  confirmed = morning_brief_helpers.mark_proved_rows(confirmed,
              <step 2 answer, the plan_fact_closes result>)
  owed_table = prep_pipeline.build_owed_table(confirmed,
              user_person_id=<the primary user id>, now_date=<today, YYYY-MM-DD>)
  (len(pending) feeds the one "needs your call" pointer line, never a row)

prep_pipeline.assemble_prep_sections, every keyword it takes:
  walk_out_with (required, one sentence), meeting_details (required, text),
  changed_lines, decide_lines, decisions_on_record, owed_table,
  discuss_bullets, talking_points, questions, tiles, timeline,
  supporting_sections, extra_sections, changed_summary, decide_summary,
  needs, source_reads ({"mail": "read"|"absent"|"failed", ...}),
  operator_supplied (bool), carried (the `lines` hub_meeting:carried_points
  answers, unchanged)
  It answers {"sections": [...], "exec_header": {...}, "sources_consulted": [...],
  "parts": {...}} (pass `parts` to make_brief_from_json unchanged).

One section, as make_brief reads it (every key but heading is optional):
  {"heading": "<section title>",
   "body": "<paragraphs; a paragraph floor such as Where We Left Off counts
            the sentences HERE, never in bullets>",
   "bullets": ["<one line each>"],
   "table": {"headers": [...], "rows": [[...]], "column_widths": [...]},
   "tiles": [...], "timeline": [...]}
exec_header: {"verdict": "<one sentence, required>", "changed": "...",
              "decide": "...", "needs": "..."}

The step 3 args_file holds:
  {"json_payload": {"output_path": <step 1 path>, "brief_kind": "call_prep",
   "title": "...", "subtitle": "...", "sections": [...], "exec_header": {...},
   "workspace_root": "<WS>"}}
  Its answer: rel (the landed file, for step 4 and the opener), opener_line.
Step 1's answer: path, slug, refresh (step 4's slug and refreshed).
```

**On the Morning Brief's prep leg, step 4's line differs in exactly three values:** `"fired_via": "<the Phase 2.9 receipt_fired_via: scheduled or catchup; manual when the brief was asked for in chat>"`, `"generated_by": "morning-brief"`, and `meeting_start` is REQUIRED (the meeting's own start from Step A). Everything else on the line is the same.

**Say where it went by printing `opener_line`, verbatim (F2-6; FIX3 F3-4, ruling R-RW-4).** The landing answers with `opener_line` ALWAYS, in one of exactly two forms: `Saved to <the path on the customer's own computer>.` when the run knows that path, and the one saved-location sentence when it does not. **Print that string and write nothing else of your own about the location** -- no folder trail, no arrow-separated breadcrumb, no session path. **`opener_line` is the LAST line of the prep turn, and nothing follows it** -- no headline link, no arrow line, no "I didn't search …" note (R-RW2-4 second half; CONTRACT Rule 3's landing sentence).

R-DELIV1-2: a document that landed on the customer's machine is named by the path on that machine or it is named in words, and there is no third answer. The 2026-09-20 walk invented a breadcrumb with a character that appears nowhere in the workspace; it read like a path and was not one. The 2026-09-21 re-walk did something worse -- it landed the prep correctly and announced it as `→ Call Prep — <Name>`, an arrow and a title with no target at all -- which is why the sentence is the module's now instead of yours. Both shapes are a leak class the door refuses.

**Persist the pointer WORKSPACE-RELATIVE (SPEC BRIEFMERGE §C).** `res["path"]` is absolute — correct for `make_brief`, wrong for the substrate. Anything this skill writes into an event (`brief_path` on the prep receipt, any deliverable pointer) goes through `workspace_paths.to_workspace_relative(res["path"], workspace_root)` first, and `workspace_paths.assert_workspace_relative` refuses an absolute value at the write. An absolute path is valid only on the machine and in the session that produced it: a prep generated in a cloud session, or on the CEO's other computer, yields a card that reads "This file can't be found on your computer" everywhere else (field-verified 2026-08-08 — the files were all present in the synced meetings folder; the pointers had rotted). Readers resolve back at render time via `workspace_paths.normalize_persisted_path`, which also repairs legacy absolute rows on READ — history is never rewritten.

**Cloud-aware opener (v5.9.2, platform-neutral v5.11.1 — MANDATORY on both paths).** A `computer://` link only opens a file that exists on the customer's own machine. A workspace mounted from Google Drive, OneDrive, or SharePoint resolves to a session-scoped root, so the `computer://` form is a guaranteed "Failed to load local file." there (QMG field reports 2026-07-28 / 2026-07-31 / 2026-08-11 — the third was a OneDrive/SharePoint workspace the v5.9.2 Drive-only lookup could never serve, BUG-8538). Check the shape, then emit through the cloud-aware opener:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"drive_web_url": "<the web link you found, or an empty string>", "rel": "<rel from the brief answer>", "workspace_root": "<WS>"}, "name": "morning_brief_helpers:prep_opener"}'
```

The answer is `{session_scoped, opener_url}` (MIGRATE3-MB): `brief_path.is_session_scoped_path` and `get_brief_opener_url` over the landed document, asked beside the data; `session_scoped` is the `BRIEF_SESSION_SCOPED` path gate. When `session_scoped` is true, look up the brief's web link on the workspace's OWN cloud platform after it is written and synced, and send the same line again with that link as `drive_web_url`. Discover the drive tool with the workspace host preferred, `tool_discovery.discover_drive_tool(tools, "search", prefer_platform=tool_discovery.infer_workspace_drive_platform(workspace_root))`, never first-match: with Google Drive AND Microsoft 365 both connected, first-match can search the drive that does not hold the workspace (BUG-8538). For `google_drive`, search the filename under `_hq/meetings/` and use the Drive web link; for `onedrive` or `m365_sharepoint` (the M365 connector's file surface spells `sharepoint`, e.g. sharepoint_search), the same search, and use the OneDrive or SharePoint web URL. Lookup empty-handed and another drive connected (with or without an inferred preference): try the other before giving up. If no lookup succeeds there is NO link for a cloud-mounted workspace (SPEC_NIGHTM2 §5 item 2): `opener_url` is an empty string rather than a dead one carrying this run's own id, and the footer then says where the brief went in words with no href.

**Name spelling (v4.6.1 S3 / F-50 P2b).** The `title`'s attendee name — and every attendee name in the sections — is the RESOLVED person record's spelling (`entity_resolve` display_name / `canonical_name`), never a calendar-invite or transcript spelling. Raw spellings survive only inside verbatim quotes; an unresolved attendee keeps the as-heard spelling until a record exists. Full rule: `shared/ENTITY_RESOLVE_PROTOCOL.md` § Display names.

**Surface in chat (per CONTRACT.md Rule 3: the file card first, then the landing's own sentence as the pointer; no headline link):**

1. **`opener_line` closes the turn.** (READONLY1, cr1#127: when the path the door answers — its `rel` / `opener_line` — is a dated sibling of the one you asked for, `<stem>_<YYYY-MM-DD>.docx`, yesterday's file was read-only and today's brief was saved beside it. Say that in one sentence before the opener, in the shape "Yesterday's file was read-only, so today's brief was saved beside it as <name>."; the opener then names the sibling. Never import the writer to read a note; the door's answer is the fact.) The prep's pointer is the landing's `opener_line` (`Saved to `<the path on the customer's own computer>`.`, or the one saved-location sentence), printed verbatim as the LAST line of the chat turn, after the synthesis and the Sources section. **No H2 headline link follows it and none precedes it** (R-RW2-4 second half): the 2026-09-21 and 2026-09-23 walks both closed on `→ Call Prep — <Name>`, an arrow and a title with no target, and a headline link beside a saved-at line is the same pointer said twice, once dead. ("Call Prep" is the ONE name for this deliverable everywhere — doc cover, folder — never "1:1 Prep".) **The chat `Sources:` section keeps its per-record link format (CONTRACT Rule 3 / `_hq/CONVENTIONS_SOURCE_LINKS.md`) — `[Title — date](connector-returned URL)` per record actually read — and `assembled["sources_consulted"]` (PREPSRC1) CONSTRAINS its membership:** never link a record from a source family absent from that list (the render did not consume it), and never omit a family on it (a consumed family with no linkable record gets its plain-language label as a non-linked bullet — operator input, for instance, has no URL). Both surfaces derive from that one list. **This is an instruction, not a gate:** `sources_consulted` has no renderer-side filter behind it (`chat_output_renderer._render_sources_inline` takes whatever it is handed), so nothing catches a chat Sources bullet the document's line does not support. Honour it by hand.

2. **File card first (CONTRACT Rule 3, owner ruling 2026-11-03).** Every file this turn made, this document included, comes back in the chat as a file card before the summary and before any link: call `SendUserFile` with the file and `display: "render"` (load it through the host's tool search when it is not in the tool list yet; a tool that has to be loaded is present, not absent). On a merged seat the card tool runs in this chat and cannot read the customer's computer, so stage the landed file into this session's own scratch first (the device staging tool, or the staged copy `plan_delivery` makes) and card that copy; never hand the card tool a path on the customer's computer, and never paste the file's bytes as text. Only where this chat has no file-card tool at all does the link or the saved-to line stand in for the card, and then `deliverables.card_absent_line()` is said once, in plain words, under it. A path in words is not delivery. The call is the landing's own `card` (the door's answer carries it beside `opener_line`), made before the synthesis; `opener_line` still closes the turn as its last line of text.

3. The brief is a `.docx` (not `.md`) — `brief_writer.make_brief` produces a polished Word document with the canonical Command Room typography per v2.14.32.

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary.
- Bad: "First time prepping you. I made 2 calls: standard depth · auto_fire=24h"
- Good: "First time prepping you. I set 2 defaults: standard depth · auto-prep 24 hours before each meeting"

If the meeting has `related_thread_ids[]`, add a cross-ref line at the top of each related project's session notes pointing to the brief's `_hq/meetings/` path (matches the cross-ref convention from `meeting-notes` Step 4).

**Session Notes convention:** Session notes live at `[WORKSPACE_ROOT]/[Project Folder]/SESSION_NOTES_<folder name>.md`, named for the project folder exactly as spelled (`shared/WORKSPACE_API.md` § Session notes file). For example, the project folder Northstar holds `Northstar/SESSION_NOTES_Northstar.md`; a folder that already holds notes under an older spelling keeps that file. Briefs do NOT save next to session notes — briefs live in `_hq/meetings/` per the canonical path above.

## How to Use

```
"Prep me for my 2pm meeting"
"Prep me for the call with [Company/Person]"
"Get me ready for the [Project Name] kickoff"
"Meeting brief for [Person's] 1:1"
"What do I need to know for the Board meeting?"
```

The skill automatically finds the meeting and builds the brief.

## Executive Output Standard (EXEC1, v3.20.0+) — INVERT THE DOCUMENT

Call-prep was the headline violator: it opened with Meeting Details (which the CEO already knows) and buried "Suggested Outcome" + "Decisions Needed" at the bottom of 2-4 pages. Per `shared/EXECUTIVE_OUTPUT_STANDARD.md`, the document is INVERTED. **Zero new computation — this is pure reordering.** Pass `make_brief(brief_kind="call_prep", ...)` an `exec_header`:

- **verdict** = the current **Suggested Outcome** / **Walk-out** ("Walk out with: Apr 30 cutover confirmed"). The standalone "Suggested Outcome" / "Walk-out" section at the bottom is SUBSUMED — it becomes the verdict at the top, not a duplicate block at the end (no-duplication + net-length rules).
- **DECIDE** = the lead of **Decisions Needed**.
- **CHANGED** = the lead of **Changed Since Last Touch** (or "Nothing new since last touch." when nothing moved — `assemble_prep_sections` fills the nothing-form automatically).
- **NEEDED** = the single reader-action, if any (most call-prep briefs have none → "Nothing from you.").
- **Meeting Details drops to section 2** — directly under the exec header.

The full section content is unchanged; only the ORDER flips and the lead moves to the top. The per-section content floors below still apply. **Sync rule (same commit): the section order lives in `prep_pipeline.assemble_prep_sections` and is described here. Since BRIEFMERGE there is no third copy — the scheduled leg reads THIS file at fire time — so those two are the whole sync surface.**

**Exemplar anchor (SPEC OUT8).** Before composing, load the kind's structural exemplar — `exemplars.get_exemplar("call_prep", workspace_root)` (`shared/scripts/exemplars.py`) — and anchor STRUCTURE on it: visual placement and proportions (for call-prep, `assemble_prep_sections` owns the section list — the exemplar anchors layout within it, never against it). Workspace exemplar (`_hq/exemplars/call_prep/`) beats the shipped seed; `None` = compose on the defaults above, unchanged. **Contract beats exemplar beats default** — an exemplar never licenses skipping the exec header or any gate, and it anchors structure, never facts: no name, number, or claim from the exemplar may appear in the brief. After saving, run `exemplars.scan_docx_for_exemplar_tokens(docx_path, exemplar["text"])`; a finding means exemplar placeholder content leaked — fix the sections payload and re-save AT MOST ONCE (the visual-pass posture, warn-only). When the user gives structural feedback on a delivered brief ("make it like this", reorder/drop a section), capture it with `exemplars.append_structural_correction(workspace_root, kind="call_prep", direction=..., section=...)` — capture only; the exemplar itself is updated by the weekly `learning` job's exemplar leg, automatically at the shipped floors and narrated in the morning brief with a one-word undo (`shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The exemplar anchor").

## What You Get

The brief is structured around the **five blocks** (v4.5.2 S1, the FINDINGS F-60 PROPOSAL): ① walk-out-with ② changed since last touch ③ decide ④ owed both directions ⑤ sourced talking points — plus the pipeline-appended **Sources** line (PREPSRC1, always last). `prep_pipeline.assemble_prep_sections` owns the section order — both prep paths call it. Every section is required (omit only when no signal exists for it; never pad with placeholder text). **Order (EXEC1-inverted): the exec header is first.**

> **Sync rule (v3.11.1+ / v4.5.2, narrowed by BRIEFMERGE):** If you add, rename, or reorder any section below, update `prep_pipeline.assemble_prep_sections` **in the same commit**. That is now the entire sync surface: the scheduled path reads THIS file at fire time instead of carrying its own section list, so the drift that made this rule necessary (pre-v3.6.4 the upcoming-meetings orchestrator silently dropped content from any section it didn't know about) is structurally gone.

- **Exec header (EXEC1 — first block; block ①):** verdict (= the walk-out objective, one sentence, the concrete win) + CHANGED / DECIDE / NEEDED leads. Replaces the bottom-of-document "Suggested Outcome" as the lead.
- **At a Glance (visual layer, v4.5.2 S1):** stat-tile band — days since last touch · you-owe / owed-to-you counts with oldest age · engagement touch #. Built by `prep_pipeline.build_prep_tiles` from substrate only; **a tile with no data is DROPPED, never rendered empty** (the band is omitted entirely when nothing is known).
- **Meeting Details:** Who, what, when, where, duration, project routing
- **Relationship Timeline (visual layer, v4.5.2 S1; durable source per SPEC HIST1 D7):** compact strip of meetings + key touches since engagement start, current meeting marked. Source the points from the durable per-person compiler — `render_person_history.person_timeline_points(workspace_root, person_id)` (one derivation, every surface; it already dedups, humanizes, and caps) — and feed them straight into `prep_pipeline.build_relationship_timeline` (which appends the current-meeting marker; still dropped below 2 points). Never re-derive timeline points from a raw events scan here. The same compiler's lineage lines + recorded facts feed the per-attendee Relationship Context block ("prefers Signal", a recent role move) — substrate-derived only.
- **Relationship Context:** Per-attendee — how you know them, last interaction date, top 3 things they care about, what they've delivered / asked for recently, any open commitments to/from them
- **Where We Left Off:** Last meeting summary + what was decided / committed; pulled from Granola transcript if available
- **Changed Since Last Touch (block ②; replaces the prior-brief-gated "Since Your Last Brief"):** what moved since the last meeting with these attendees — project events, reschedules, AND **overnight mail from the declared mail backend scoped to attendee addresses** (cost-bounded: one search per meeting, cap 10 threads). Present whenever there is any delta signal, prior brief or not — the F-60 dogfood brief missed an attendee's overnight deliverables because the old section only fired off a prior brief file. 3-6 bullets, each one fact with its source + date.
- **Progress Since You Last Met:** What's been done across this project since you last met (the thread payload's `recent_activity` — event rows + session-notes blocks — plus deliverables)
- **Open Items & Blockers:** What's stuck, who owns what, why it's stuck if known
- **Owed — Both Directions (block ④; replaces "Commitments Tracker"):** a **two-column table** (You owe | Owed to you) built by `prep_pipeline.build_owed_table` from `commitment_state.match_commitments_to_meetings` — matched by counterparty id OR name-mention in the item's own text, **undated items included** ("no date set" renders plainly; a missing due date must not hide an item on the day of the meeting — F-44's fix carried into prep). **INTAKE2 (2026-08-01) — the table renders the CONFIRMED half only.** The matcher deliberately applies no `pending_review` filter (F-44: a missing due date must not hide a relevant item), so filtering is the caller's job: split the matched rows with `cru_match.split_pending_review(...)` and pass only the confirmed half to `build_owed_table`. Pending rows are UNCONFIRMED extractions — nobody agreed they are real work — and walking into the room believing one is exactly the failure this block exists to prevent. **The pre-INTAKE affordance — a pending row rendered as a table cell with its own inline confirm nudge — is RETIRED as a contract**: a second review surface inside a prep brief contradicts the one-list doctrine, and the needs-your-call queue is THE review surface. Note precisely what that means at the code layer: `prep_pipeline._owed_cell` still carries the branch that decorates a pending cell, and it stays there — it simply becomes unreachable once callers pass the confirmed half, because no pending row ever reaches it. Do not read the surviving branch as permission to pass one. When attendees have pending rows, the block carries ONE labelled pointer line beneath the table, mirroring the in-code precedent in `surface_drivers` / `render_master_tracker`: *"N unconfirmed extraction(s) waiting. Say `needs your call` to clear them. They are not counted in the table above."* Drop the line at zero; never pad it. Followed by **Parked to Discuss** — the RETIRED discuss-later list (`commitment_to_discuss`) filtered to these attendees. MLK1 (2026-07-21): drain-only — no capture path writes new items, but the block keeps rendering attendee-matched OPEN items until the backlog drains (deleting the reader would strand the live parked intentions invisibly). Omit the block when nothing matches; it disappears naturally once the list is empty.
- **Talking Points (block ⑤):** Key topics to cover: 4-7 specific items with one-line framing for each. **Every line ends with a source cite** (`(email, Jul 7)` / `(meeting, Jun 30)` / `(commitment, May 22)` / `(sweep, Jul 7)`). `assemble_prep_sections` REJECTS unsourced lines; no ungrounded filler survives to the page. **When 2+ external attendees are on the call, prefix each item with the target attendee** (e.g., `→ Bo: Push on NetSuite cutover date. Apr 30 was soft (email, Apr 22)`). Solo external attendee = no prefix needed.
- **Questions to Ask (block ⑤):** 3-5 specific questions tied to actual blockers, not generic "how's it going" filler. Same source-cite requirement as Talking Points. **When 2+ external attendees, prefix each question with the target attendee** (same convention as Talking Points).
- **Decisions Already On The Record:** Decisions previously logged for this project (the thread payload's `decisions` section — era-tolerant, supersession already folded, so a superseded decision never appears here) — the "don't relitigate" block. 2-5 bullets max, each one line: decision + date. Skip if no priors exist.
- **Decisions Needed (block ③ — DECIDE):** the open decisions this meeting is positioned to close, from the `decision_pending` rows in the thread payload's `decisions` section, with the tradeoffs of each direction
- **Cross-Project Insights:** Patterns from related projects that might bear on this conversation — seed from the thread payload's `cross_thread` rows (attendee-linked notes and decisions on sibling threads, each labeled "related, from [project]")
- **Risks / Watch-outs:** Anything that could derail the call (recent friction, unresolved disagreements, sensitive topics)
- **Sources (PREPSRC1 — pipeline-appended, always last):** one plain-language line ("Built from: …") naming what the render actually consumed. `assemble_prep_sections` derives and appends it from `source_reads` + the page's cite-mandated lines + the structural blocks + `operator_supplied` — never compose it by hand (a hand-built Sources section raises `PrepContractError`), and never list a planned source that came back empty. Absent when nothing was consumed (legacy calls unchanged).
- **Suggested Outcome:** *(EXEC1 — now rendered as the exec-header VERDICT at the top, not a separate bottom block)* What "good" looks like for this call in one sentence

**Learned section weights (Phase 6 Loop 3).** Before rendering, consult the section weights the weekly `learning` job's prep leg (`learning_pass.run_prep_leg`) learned from prep-vs-transcript grading, stored in this skill's config: `from prep_grading import section_weight` → for each gradable section (Talking Points / Risks — Watch-outs / Questions to Ask / Decisions Needed), if `section_weight(cfg, <meeting_type>, <section>) == 0`, DROP that section for this meeting-type (it's been rendered-but-empty in that context — the CEO approved dropping it). A missing weight defaults to 1.0 (render normally), so a fresh workspace produces every section exactly as before. This never drops a section that has real signal for THIS meeting — it only suppresses one the CEO agreed is dead weight for this meeting-type. `cfg = get_config(workspace_root, "call-prep", DEFAULTS)`; `section_weights` is a learned key populated only by the `learning` job (never asked in the first-run questionnaire). It is written AUTOMATICALLY at the shipped floors and narrated in the morning brief in the past tense with a one-word `undo` — the CEO is not asked first.

## Brief Format — required content depth (v2.10.1+)

The brief is a **deliverable, not a stub**. It runs 2-4 pages, 800-1500 words. The .docx is what M opens 5 minutes before the meeting and reads top-to-bottom. Skinny briefs are a fail.

Apply the Universal writing standards in `shared/VOICE_CALIBRATION.md` § "Universal writing standards (all composer skills)" (structure, specificity, floors — they do not override this skill's voice).

**Substantivity test — run on EVERY claim before returning the brief:** "Could M act on this in the meeting?"
- FAILS: "Sam is the decision-maker." / "Acme is a freight company."
- PASSES: "Sam approves tech buys solo up to an amount, and your price is under it, but last week Rio asked about ROI and Sam seemed surprised Rio cared. Confirm the approval path is still Sam-only."

A claim that only states a fact, with no action it unlocks, fails — cut it or make it actionable.

Per-section content floors (count, then fix — a floor without a count is not a floor):

- **Meeting Details** — full block: title, time, duration, location/link, all attendees with roles, project routing
- **Relationship Context** — one paragraph per attendee (3-6 sentences each). Not a one-liner. Include how user and they last interacted (date + topic), what they care about, what they've been pushing on, any open ask in either direction. If multiple attendees, each gets their own block.
- **Where We Left Off** — at least 1 paragraph (4-8 sentences). If a Granola transcript exists for the last meeting, pull 2-3 DIRECT quotes from it — zero quotes when a transcript is available = failed floor; rewrite. If only email history, summarize the last 2-3 thread movements.
- **Changed Since Last Touch** — bullet list, 3-6 items. Delta = everything since the last meeting with these attendees: project events, calendar reschedules, and overnight mail from the declared mail backend scoped to attendee addresses (cost-bounded: one search per meeting, cap 10 threads). Each bullet is one fact WITH its source + date: new email subject + date, new commitment + owner, new decision + date, new transcript reference. **Tone:** "Here's what's new since last time you walked into this room" — not a restatement of the relationship. Omit only when genuinely nothing moved (then the exec header CHANGED line says so).
- **Progress Since You Last Met** — bullet list, 3-8 items minimum. Tied to specific events / dates / deliverables. "Sent revised pricing model on Apr 18" not "made progress."
- **Open Items & Blockers** — bullet list, every open item the thread payload carries (open-commitment rows + anything stuck in its session-notes blocks), with owner + aging.
- **Before the Owed table: a prep never closes anything, and a proved item is never offered (D-T2B-1, M 2026-09-27, narrowing EXIT1 of 2026-09-07).** A typed prep runs NO close writer: not the fact closer (`apply_fact_closes`), not the calendar closer, not any other. Those run only in the scheduled exit-doors maintenance job and on the on-demand `pull up <name>`. The 2026-09-27 walk caught a prep running the close door and writing a calendar-close receipt; with eligible rows it would have closed commitments nobody asked it to close. MANDATORY, immediately before building the table below: run step 2 of the required call sequence, the READ `exit_doors:plan_fact_closes` through `run_helper`, with `only_person_ids` = the attendees' resolved person_ids. Build the table over the open set exactly as the record shows it, and pass the confirmed matched rows and step 2's answer through `morning_brief_helpers.mark_proved_rows(rows, fact_plan)` (pure, in the plugin, no workspace read or write) before `prep_pipeline.build_owed_table`: every row the answer reports as proved keeps its place in the table and carries ONE statement after its title, `morning_brief_helpers.PROVED_ROW_SUFFIX` ("looks finished on the record"), and nothing else. **Never write a sentence offering to close things**, and never ask: asking the CEO to say the word about an item in the ninety seconds before a call is worse than useless. Run step 2 ONCE per prep.
- **Owed — Both Directions** — the two-column table (You owe | Owed to you) from `prep_pipeline.build_owed_table`. Every matched CONFIRMED open commitment, original phrasing + due date + aging; undated rows render "no date set" (never blank, never dropped). Unconfirmed extractions are split out with `cru_match.split_pending_review(...)` before the call and never appear as rows (INTAKE2) — they get the single `needs your call` pointer line described in block ④ above, or nothing. Omit the section only when the matcher returns nothing confirmed in either direction — never render an empty table frame.
- **Talking Points:** 4-7 items. Each item is a one-sentence frame with the tension named, never a bare topic, **ending with its source cite** (`(email, Jul 7)` / `(meeting, Jun 30)`, enforced by `assemble_prep_sections`, which raises `PrepContractError` on an unsourced line; ground the line or cut it). "Pricing tiers" fails; "Push on net-30: they asked for a discount last call (meeting, Jun 12)" passes. **Multi-attendee prefix rule:** if the meeting has 2+ external attendees, prefix every item with `→ <FirstName>:` so the user can tell at a glance who to push each point with. Single external attendee = no prefix.
- **Questions to Ask:** 3-5 specific questions, each rooted in a known blocker or prior statement, **same source-cite requirement**. Generic questions are banned: "How's the project going?" / "anything we should be aware of?" fail. Tie to actual context ("What did Bo land on for the NetSuite mapping? Is the Apr 30 cutover still real? (email, Apr 22)"). **Multi-attendee prefix rule:** same as Talking Points, a `→ <FirstName>:` prefix when 2+ external attendees.
- **Decisions Already On The Record:** bullet list, 2-5 items max. Pull from the thread payload's `decisions` section. Format: `<decision in one line>, <date>`. Skip if no priors exist; never pad. Purpose: stop the user from re-litigating something already settled.
- **Decisions Needed** — list each decision with the options + tradeoff in one sentence per option. If no decisions need to land, omit the section.
- **Cross-Project Insights** — at least 1 if any pattern is detectable across other active projects in this org. Omit if nothing connects.
- **Risks / Watch-outs** — at least 1 if any sensitive thread or recent friction exists. Pull from the thread payload: `cracks_watch_feedback` rows in `recent_activity`, or `decision_pending` rows in `decisions`. Omit if everything is clean.
- **Suggested Outcome** — one sentence. What does success look like for this call?

**Hard rule:** if a section has no signal, omit it entirely — don't write "TBD" or "no information available." Empty placeholders are worse than missing sections; they signal the brief was generated lazily.

### Output-contract gate (B3 — pre-save, before the voice gate)

`make_brief` validates the structured `sections` against `shared/scripts/output_contract_validator.py` `RULES_BY_KIND["call_prep"]` BEFORE `Document()` is built (canonical order: contract → voice → render → leak scan). It checks the per-section floors above (Talking Points 4-7, Questions to Ask 3-5, Progress Since You Last Met 3-8, Decisions Already On The Record 2-5, Relationship Context ≥3 sentences/paragraph, Where We Left Off ≥4 sentences) and the no-placeholder rule — but **only on sections that are present** (omit-don't-pad means absent sections are never demanded; only Meeting Details is unconditional).

**Rewrite-on-failure loop:** if `make_brief` raises `OutputContractError`, read each violation's `section` + `fix_hint`, rewrite ONLY the failing sections — expand thin ones with real substrate signal (never filler), or remove placeholder text / omit the section — and call `make_brief` again. Maximum 2 retries, then surface the failure plainly to the user instead of shipping a substandard brief.

**Client safety:** the 800-1500 total-word floor is REPORT severity (warn) — it never blocks a save. A young or sparse client workspace genuinely can't reach 800 words; expand with real signal, or pass `contract="report"` and tell the user the brief is thin because the workspace lacks signal. Never pad. For an internal-only meeting, pass `contract_profile="call_prep_internal"` (relaxes the floor to 500-1500 and uses the internal section list below).

**Sync rule:** if you change any count/floor in this section, change the matching entry in `output_contract_validator.py` `RULES_BY_KIND["call_prep"]` (and `PROFILE_RULES["call_prep_internal"]`) in the same commit.

### Internal-meeting variant (v3.6.3+)

When ALL non-user attendees share the user's primary domain (internal-only meeting — the attendee-mix rule the morning brief's prep leg applies at discovery, `orchestrator-morning-brief.md` Phase 2.95 Step A), the section template changes. The external prep sections (Relationship Context, Cross-Project Insights, full attendee bios) are dropped — the user knows their teammates. The brief becomes project-context prep instead.

Internal-only section list, in order:

- **At a Glance** — same stat-tile band + drop rule as external (v4.5.2 S1)
- **Meeting Details** — same as external
- **Relationship Timeline** — same as external (dropped below 2 points)
- **Where We Left Off** — last 1:1 or sync with this internal attendee on this project (Granola transcript + last commitments exchanged)
- **Changed Since Last Touch** — same delta logic as external: project events, reschedules, and overnight mail from the declared mail backend scoped to attendee addresses since the last touch (cost-bounded: one search per meeting, cap 10 threads)
- **Project events since last meeting** — what's moved on the project itself in the last 14 days (the thread payload's `recent_activity` event rows, narrowed to the last 14 days — the profile's window is wider; never a by-hand events read)
- **Owed — Both Directions** — the same two-column table as external, scoped to what user owes the attendee + what the attendee owes user, with aging. This is the core of internal 1:1 prep — interpersonal, not project-wide. Plus **Parked to Discuss** for this attendee (drain-only since MLK1 — renders open leftovers until the retired list empties).
- **Decisions stuck** — decisions logged as `decision_pending` for this project where this attendee is owner or blocker
- **Decisions Already On The Record** — same as external (don't relitigate)
- **What to drive** — talking points, sourced-line rule + multi-attendee prefix rule still apply if 2+ internal attendees
- **Sources** — same pipeline-appended consumption-derived line as the external template (PREPSRC1); always last, never hand-composed
- **Walk-out** — what the user wants decided / committed before leaving the room (one sentence — rendered as `exec_header.verdict`, same as the external walk-out)

Dropped vs external template: Relationship Context, Progress Since You Last Met (folded into "Project events since last meeting"), Questions to Ask (collapsed into "What to drive" — questions ARE the talking points in internal 1:1s), Cross-Project Insights, Risks / Watch-outs.

The internal variant exists because orchestrator v2.14.36+ surfaces internal meetings for prep, but the external section template doesn't fit them. M's 2026-05-07 feedback: *"if there are no external participants it is not prepping me — it should pull context if possible."* Now: it does, with a section list that matches what internal prep actually needs.

**Voice:** match the user's tone — direct, executive, specific, no filler. Voice comes from `shared/VOICE_CALIBRATION.md` plus the workspace's calibrated override at `_hq/voice/voice-block-call-prep.md` if present (the override supersedes section-by-section).

**Provenance (v2.14.32+ correction):** every claim that came from a connector should be traceable through events.jsonl (the `connector_read` events written silently per `shared/PASSIVE_CAPTURE.md`). The brief .docx itself does NOT carry a provenance footer — `shared/scripts/brief_writer.py` hard-codes the footer to `Command Room` per the v2.12.4+ forwardable-clean rule. Pre-v2.14.32 some briefs leaked `Source: ... | Fired: ... | Inputs: ... | TTL: ...` into the document body; that footer pattern is dead. Provenance lives in events.jsonl, not in the shareable doc. The one user-facing exception is the plain-language Sources section `prep_pipeline.build_sources_section` derives from consumption (PREPSRC1) — it names WHAT informed the brief, never internal tokens. **Verifying a provenance claim on a prep artifact queries the SOURCE (the live thread, the transcript service), never the workspace's processed summaries** — transcript-derived content is not on disk, so a workspace grep proves nothing in either direction.

## Triggers

- "prep me for"
- "prep call"
- "meeting prep"
- "brief me for"
- "get me ready for"
- "what do I need to know for"

## Connected Tools

- **Google Calendar** — Find the meeting, extract attendees and agenda
- **The declared mail backend** — Search for recent email threads with attendees. Resolve the tools through the seams in ONE call each — `tool_discovery.discover_mail_search_tool(tools, declared=connector_config.declared_backend("email"))` and `tool_discovery.discover_mail_thread_fetch_tool(tools, declared=connector_config.declared_backend("email"))`. The seam resolves the declared backend first, using that provider's own operation vocabulary, and refuses to substitute another product's tool; with nothing declared it asks instead of guessing when nothing is declared, and a refused job answers its own line (cr1#1877 slice 2): skip the mail source and say that `reason` once. Never name a provider tool. The attendee scope is an INTENT, spelled with the adapter's own keys and compiled per provider by `connector_adapters/mail.py` — never a provider query operator, provider field, or URL host: `{"any_of": [{"from": "<attendee address>"}, {"to": "<attendee address>"}], "not_draft": true, "after": "<the last-touch date>"}`. Both directions are deliberate — mail the CEO SENT this attendee is half the delta. The adapter's vocabulary is a CLOSED set (`unread`, `in_inbox`, `in_sent`, `from_me`, `not_draft`, `from`, `to`, `subject`, `newer_than`, `after`, `message_id_lookup`, `any_of`) and a key outside it compiles to NOTHING — the search does not error, it silently widens. `since` is the near-miss to know about: it reads like a key, it appears in the adapter's own module docstring, and it is not compiled. Use `after`. The cost bound (one search per meeting, cap 10 threads) is stated with the Changed Since Last Touch block and is not restated here. **The mail resolution has exactly three outcomes, and the prep records which one it got (SPEC PREPSEAM1 DD-3):** the seam resolved a tool and the read succeeded → `sources.mail: "read"`; **no** mail backend resolves at all (`tool_id is None`, nothing declared and nothing discovered) → `sources.mail: "absent"`, the mail-derived material simply does not exist for this prep and the prep is NOT degraded; the declared backend is present but the resolution or the read ERRORS → `sources.mail: "failed"`, and the generator RAISES so the leg records that meeting `degraded` with the reason (`prep_leg.run_prep_leg` catches it per meeting). A resolution failure that is swallowed and rendered as a thin brief is the defect this rule exists to end — an absence and a failure look identical in the document and must never look identical on the record.
- **The declared chat backend** — Pull recent messages about the project or people. Resolve the tool with `tool_discovery.discover_chat_tool(tools, operation, declared=<the declared chat row>)`; when `connector_adapters.chat.resolve_chat_provider` returns None the workspace has no chat backend and this source simply does not exist for this prep — skip it silently, never mention it. **Read-only, live, and source-linked (SPEC CHATSCAN1 §C):** this is an on-demand query at prep time, it writes no commitments, and every chat line it surfaces carries its link back to the message per `_hq/CONVENTIONS_SOURCE_LINKS.md`. When the backend can only sweep chat partially, append `connector_adapters.chat.plan_scan(provider)["coverage_note"]` verbatim rather than letting the section imply it saw everything.
- **The meeting-notes connector** — Retrieve notes from past meetings with these people, resolved by `tool_discovery.meeting_notes_tool(workspace_root, tools, "get_notes")` (cr1#1877 slice 3a): only the connector the owner set up for meeting notes, never one found by its name. With none set up the answer carries `query` (`meeting notes`) and no tool: use the meetings tool the host's plain `meeting notes` tool search loads, and when the answer's `ask_line` is set, say it once in chat, never inside a saved file, brief or note (cr1#1877 slice 3a, 155p); a refused job answers its own line and nothing else is tried
- **entities.json** — Canonical relationship context on attendees (how you know them, last interaction, key notes) per `shared/PASSIVE_CAPTURE.md`. Legacy `_hq/PEOPLE.md` is read as a fallback if present.
- **The canonical thread payload** — `morning_brief_helpers:thread_payloads` through the read door, profile `"call-prep"`, per the MANDATORY context load above: open commitments, prior decisions, recent project events, and session-notes narrative for the resolved project, in one provenance-stamped payload. Legacy `_hq/MASTER_TRACKER.md` is read as a fallback if present.
- **Prior briefs + prep receipts** — `prep_pipeline.find_existing_prep_brief` (by meeting id) for refresh-in-place; `prep_brief` receipts in events.jsonl are the existence signal other surfaces read (never glob filenames to answer "was this meeting prepped?")
- **Session Notes** — Project narrative and history, consumed through the thread payload's `recent_activity` session-notes blocks (never read directly — MANDATORY context load above)
- **PROJECT_CONTEXT** — Extract relevant background

**The connector reads for one meeting go in ONE turn (cr1#1808).** Once the tools are resolved, the reads above do not depend on each other: the meeting's own calendar details, the mail search for each attendee (both directions), the chat search, and the transcript of the last meeting with these people. Make them together, as parallel tool calls in one turn, never one after another; only a read that needs another's answer (a full thread fetch after its search) waits for the next turn. The personal-sources check is asked BEFORE this batch, on its own, and no read for anyone goes out until it has answered; it is never one of the batch's calls. Its answer then governs every read in the batch exactly as it governs each read alone, and nothing else about any read changes: the same tools, the same scopes, the same answers. The batch also goes out only after the context call has answered and its `coaching` part has been judged (the coaching handoff above): a meeting the pack prepares stops there, and no read for it is sent.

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

## Gotchas

- **If a connector isn't available, skip it silently.** **If no mail backend resolves, the mail-derived blocks simply do not exist for this prep — never mention a product, never apologise.** The same holds for every other source: build the brief from whatever sources ARE available, and never name the missing one in the document. The absence is recorded where it belongs — `sources.mail: "absent"` on the `prep_leg` receipt row — so "prepped with no mail" stops being indistinguishable from "prepped", without the CEO reading an apology. If no connectors are connected at all, build the brief entirely from local sources — canonical first (the thread payload via the door's `morning_brief_helpers:thread_payloads`, plus `entities.json` for attendee person records), then PROJECT_CONTEXT, with legacy MASTER_TRACKER / PEOPLE.md as last-resort fallbacks. The brief will be less rich but still useful.
- If the meeting isn't on your calendar, use the person/company name — the skill will search the declared mail and chat backends to find context
- If there's no past meeting in Granola, the skill fills that gap with email history
- The brief is saved for reference, but you can also ask "what did we discuss last time with [Person]?" to search Granola directly
- If multiple meetings exist at that time, the skill asks which one you mean
- Slack search works best if the project or people are mentioned directly in channel names or messages

## Substrate-sync (v3.14.6+ — per `shared/INGEST_SUBSTRATE_SYNC.md`)

Call-prep pulls past-meeting Granola transcripts on-demand to build "Where We
Left Off." When it fetches a transcript that has NEVER been processed (no
`meeting` event in `events.jsonl` carrying its `granola:<id>` `source_ref`), it
MUST reconcile that transcript's entities into substrate before producing the
brief — invoke `meeting-notes` on it (data layer only: `meeting` + commitments +
decisions + new people via `people_writer` dedup; no second brief, no drafts).
Idempotent by `source_ref`. This stops the gap where prepping for a call silently
reads a prior unprocessed meeting whose attendees/commitments never got captured.
Not exempt: reading a transcript for prep still has to capture what's in it.

**Never from the Morning Brief's prep leg, and never on a seat whose session holds no workspace (MIGRATE3-MB fix round 1).** `meeting-notes` still opens the workspace in python (the census counts its blocks), so running it there would read and write nothing, or worse, a folder that is not the customer's. On those runs the prep reads the transcript for its own sections and does NOT invoke `meeting-notes`: the unprocessed meeting stays unprocessed on the record, and the `meeting-capture` maintenance job and the End of Day fire, which own transcript processing, pick it up. Say nothing about it in the brief.

## What It Doesn't Do

- It doesn't attend the meeting or take notes (use the meeting-notes skill for that)
- It doesn't update MASTER_TRACKER (that's a separate operation)
- It doesn't create calendar events or send invites
- It doesn't generate a second meeting brief during the Step-above reconcile pass — that pass writes the data layer only, not deliverables

## Next Steps

After the call:
- Use **meeting-notes** to process the output and capture decisions
- Use **decision-log** to log any decisions made
- Use **people-crm** to update relationship context

## Routing (full trigger corpus)

The complete trigger family and fences for this skill, relocated verbatim from the pre-v4.5.1 description (the routing metadata is budget-capped by the platform; routing correctness is enforced mechanically by tests/triggers.yaml). Everything below remains binding at fire time.

> Walk into a specific meeting already prepped. Synthesizes calendar, email, chat, Granola transcripts, session notes, and open commitments for every attendee into one scannable brief. Use when the CEO says 'prep me for', 'prep me for my 2pm', 'prep me for the call', 'prep me for the Acme call', 'prep the call', 'prep the call with', 'get me ready for', 'what do I need to know for the board meeting', 'prep me for the board meeting', 'prep call', 'meeting prep', 'prep for my 3pm', 'prep for my 2pm'. Produces a structured brief saved to `_hq/meetings/` and surfaced as a clickable link, ready to review in the 5 minutes before the meeting starts. Also handles first-run personalization settings — use when the CEO says 'tune call prep', 'tune call-prep', 'show call prep settings', 'show call-prep settings', 'reset call prep to defaults', 'reset call-prep to defaults'. DOES NOT fire on 'brief me on today' (that's morning-briefing — all meetings, summary only), 'process the call' (that's meeting-notes — post-meeting), 'prep me for dinner' (that's people-crm). DOES NOT fire on 'prep me for my 1:1' / 'prep for my 1:1' with a direct report (team-intelligence — it owns internal 1:1s; this skill owns external-attendee meetings). DOES NOT fire on 'prep me to speak', 'prep me for the keynote', 'help me prepare for the keynote' — speaking-engagement prep is out of scope in this plugin (v3.9.0+); use memo-writer with memo_type=position_paper or memo_type=board_update for talking-point drafts.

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
