---
name: scan-for-commitments
surfaces: both
description: "One-shot bulk scan over historic Granola transcripts and Gmail threads to retroactively populate commitment events. Triggers: 'scan for commitments', 'backfill commitments', 'populate commitments', 'extract commitments from history', 'why don't I have any commitments', 'commitments are empty', 'commitments not showing up', 'where are my commitments', 'rebuild commitments from history', 'historical commitment scan', 'one-time commitment backfill'. Use when meetings/emails are on file but no commitment events exist. Idempotent — a re-run skips anything it already picked up, so running it twice never doubles the list. DOES NOT fire on 'log a commitment' (workspace-manager owns explicit single logs) or 'show me my commitments' (commitment-triage)."
---

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## Skill Boundary (v2.1; Slack leg v4.6.0)

- **Use scan-for-commitments for:** retroactive bulk extraction. The workspace has meeting events / interaction events from past Granola transcripts / Gmail threads, but no `type: commitment` events. This is the migration path that backfills them.
- **Also use it for the Slack source (v4.6.0 MC3):** when the Slack connector is present, every scan includes a recent-window pass over the channels and DMs the user participates in ("scan slack for commitments" runs the Slack leg alone). When Slack is not connected, this leg does not exist — no errors, no mention of Slack anywhere in the output.
- **The email leg covers BOTH directions (v4.6.2, BUG-3719):** inbound promises via the triaged `interaction` events (as always), plus an outbound **Sent pass** that scans the mail connector directly for the user's OWN sent promises — the lane that had no capture path (sent mail produces no interaction events, and a thread read+replied before triage never reached the inbox extractor). Forward daily coverage of the same lane is `reconcile-sent`'s sent-promise capture; this scan is the historical backfill.
- **Use `meeting-notes` for:** real-time per-meeting commitment extraction going forward.
- **Use `inbox-triage` for:** real-time per-email commitment extraction going forward.
- **Use `workspace-manager` for:** explicit one-off commitment logging ("log that I owe Aria X by Friday").

If the user's phrasing is ambiguous ("get my commitments going"), prefer this skill — it fixes the empty-views problem in one pass.

---

# Scan for Commitments

## Why this exists

Commitments in the Hub's Work tab and `triage my commitments` aggregate from `type: commitment` events in `events.jsonl`. If there are zero such events, those surfaces look empty — even when the user has dozens of historical meetings + active email threads where commitments are obvious. (History: every sidebar dashboard is retired — the People Network + Commitments Tracker pair in v2.9.0, the Workspace Map in Night M3.)

Earlier releases expected `meeting-notes` to write commitments but the contract was implicit (no schema doc, no explicit step). Many transcripts were processed without producing commitment events. `scan-for-commitments` is the one-shot fix.

This skill is also useful for: a fresh workspace ingest (workspace-ingest emits sparse `meeting` events without commitments), users migrating from prior versions, and periodic re-scans if the user adds Granola/Gmail history that pre-dates the install.

---

## Writer Contract

This skill is a primary appender to `_hq/data/events.jsonl`. It emits `type: commitment` events using the canonical schema documented in `shared/COMMITMENT_SCHEMA.md`. **`source_skill` MUST be `"scan-for-commitments"`** so the events are distinguishable from per-meeting writes (some users may want to roll back a bad scan; that requires being able to filter by source_skill).

**Append through the locked writer (SPEC GATE1 / A1).** Every commitment event MUST be written via `atomic_append_jsonl`, NOT a hand-rolled `next_seq`+`open('a')` or a raw `>>`. The helper reserves the seq and writes inside the cross-process writer lock (`_hq/data/.writer.lock`) so a concurrent append can't lose an event or duplicate a seq. Batch the whole scan into ONE call — `atomic_append_jsonl(events_path, [e1, e2, ...], holder="scan-for-commitments")` (the cost is the read+rewrite, so once-per-batch beats once-per-event). Omit `seq`/`ts` — auto-stamped. See `shared/WORKSPACE_API.md` → Append Protocol §3.

This skill DOES NOT modify or remove existing events. Append-only is non-negotiable per the events schema. If a previous scan produced bad commitments, the user can either ignore them (they'll age out over time) or run `commitment_resolved` events to close them — but this skill never edits the past.

**Extraction never creates hierarchies (SUB1).** No event this scan writes may carry `data.parent_id` — extraction pre-splits compound promises into PEERS; decomposition into sub-items is planning, and planning is the user's (`add subitems`, user-initiated only).

---

## How to Use

```
"Scan for commitments"
"Backfill commitments"
"Populate commitments from history"
"Why don't I have any commitments?"
"Commitments are empty — fix it"
"Rebuild commitments from history"
"Extract commitments from past meetings"
"One-time commitment backfill"
```

Optional modifiers:
- Window: `"last 30 days"` (default), `"last 90 days"`, `"all time"` — the **Slack leg keeps its own 7-day default** regardless (chat is far noisier than mail; a stated window like "last 30 days" widens Slack too, but "all time" caps Slack at 30 days — chat history beyond that is archaeology, not open promises)
- Source: `"meetings only"` (skip Gmail + Slack), `"email only"` (skip Granola + Slack), `"slack only"` / `"scan slack for commitments"` (just the Slack leg), `"all"` (default)
- Mode: `"dry-run"` (count and preview, don't write) vs `"commit"` (default)

---

## How It Works

### Step 1 — Audit the current state

Read `_hq/data/events.jsonl` and count:
- `meeting` events
- `interaction` events with `data.channel == "email"`
- `commitment` events (existing — may be zero)
- `commitment_resolved` / `thread_resolved` events

Surface the audit to the user before scanning:

```
Here's what I'm seeing:
- 11 meetings on record
- 47 inbound email threads
- No commitments tracked yet — that's what I'll fix
- 4 commitments already closed (I'll leave those alone)

I'll look across the 11 meetings and 47 email threads. Takes about 3-5 minutes.
Want me to show you the list first before I add anything? (yes / no)
```

If the Slack connector is present (Step 2's discovery gate), the audit adds one line: "I'll also look through your Slack channels and DMs from the last 7 days." If it's absent, Slack is never mentioned — anywhere in this skill's output. If a mail search tool is present, the audit also adds: "I'll also read through mail you sent in that window, for promises you made." — same skip-not-fail rule when absent.

If the user answers **yes** (or says "dry-run"), run the Step 5 dry-run preview first. If they answer **no** — they don't want to see the list first — proceed straight to commit mode. If they don't answer, default to the dry-run preview (the safe path).

### Step 2 — Pull the source artifacts

For each `meeting` event (within the time window):
- Read `data.source_ref` (e.g., `granola:abc123`) to get the Granola meeting id
- Resolve the transcript tool via `tool_discovery.meeting_notes_tool(workspace_root, tools, "get_transcript")` (cr1#1877 slice 3a): only the connector the owner set up for meeting notes, never one found by its name. With none set up the answer carries `query` (`meeting notes`) and no tool: use the meetings tool the host's plain `meeting notes` tool search loads, and when the answer's `ask_line` is set, say it once in chat, never inside a saved file, brief or note (cr1#1877 slice 3a, 155p); a refused job answers its own line and nothing else is tried (per CONTRACT.md Rules 9 + 21). Call its `result.tool_id`. Do NOT hardcode a per-installation MCP UUID.

For each inbound `interaction` event with `channel: "email"` (within the time window):
- Read `data.source_ref` (e.g., `gmail:msg_xyz`) to get the message id
- Resolve the mail-thread-fetch tool via `tool_discovery.discover_mail_thread_fetch_tool(tools, declared=connector_config.declared_backend("email"))` — the seam resolves the declared backend first and refuses to substitute another product's tool. Call its `result.tool_id`'s thread/conversation fetch method. Do NOT hardcode a per-installation MCP UUID, and do NOT call the seam bare: on a workspace with two mail connectors the undeclared path reads whichever platform is listed first, and the wrong one returns nothing at all.

If a source artifact is unavailable (transcript deleted, email purged), log to `_hq/CONFLICTS.md` and skip that event. Do not abort the scan — partial backfill is better than no backfill.

**Outbound / Sent pass (v4.6.2, BUG-3719).** The inbound iteration above cannot see the user's OWN promises: interaction events exist only for triaged inbound threads, and nothing ever writes one for outbound mail — so a promise the user sent (especially in a thread they read and replied to before triage ran) was historically invisible to this scan too. Like the Slack leg, the Sent pass therefore scans the connector directly instead of starting from existing events:

1. **Discovery gate:** resolve the mail search tool via `tool_discovery.discover_mail_search_tool(tools, declared=connector_config.declared_backend("email"))` (native parity across every provider in the capability manifest — Gmail, Superhuman, Outlook — including UUID-namespaced servers, which it identifies by fingerprint). The seam resolves the declared backend first and refuses to substitute another product's tool. Absent → the Sent pass doesn't exist for this scan (skip-not-fail, zero mentions). Present-but-failing mid-scan → one honest line, the rest of the scan proceeds.
2. **Fetch:** query the **in-sent-since-floor** intent over the scan's window (default 30 days; a stated window widens/narrows it — same rules as the meeting/email legs). The intent is compiled to the connected provider's operators by `connector_adapters/mail.py`, never a hardcoded operator string. For each outbound message resolve `recipient_person_ids` against `entities.json` and capture the recipients' display names + resolved orgs (for counterparty receipts and the per-org capture override).
3. **Direction doctrine (the Slack mirror, `slack_capture.classify_direction`'s email analog):** the user's own sent messages are the **primary promise source** — direction is fixed by the surface itself (Sent mail = the user's own words), so this pass extracts ONLY what the user promised. What correspondents owe the user stays with the inbound legs; quoted reply-chain text inside a sent message is NOT the user's words — extract from the user's newly-written text only. Unlike the meeting/email legs, Slack does not start from existing events — it scans the connector directly over a recent window:

1. **Discovery gate:** resolve tools via `discover_chat_tool(tools, operation, declared=<the chat job's row>)` from `shared/scripts/tool_discovery.py` (operations: `search_channels`, `read_channel`, `read_thread`, `search_users`, `read_user_profile`). If `tool_id` is None, **the Slack leg does not exist for this scan** — skip it with zero errors and zero mentions (don't say "Slack not connected"; a workspace without Slack should never hear the word). If discovery succeeds but a call fails mid-scan (auth expired, rate limit), that's connector-down: finish the other sources and add ONE honest line to the summary ("I couldn't reach Slack just now — that part of the scan is incomplete"). Never fabricate, never abort the whole scan.
2. **Identity first:** resolve the user's own Slack member id(s) once per scan — search users for the primary-user entity's name/email (`entities.json`, `resolve_primary_user`) and confirm via profile. If the user's Slack identity can't be resolved, the direction split below is impossible — skip the Slack leg with the one honest line rather than guessing.
3. **Scope + cost bounds:** channels and DMs the user participates in, last **7 days** by default, hard message cap via `slack_capture.cap_messages` (default 400, newest kept). If the cap trims anything, the post-scan summary says how much was set aside — a silently-capped scan reads as full coverage.
4. **Hygiene:** every raw message goes through `slack_capture.normalize_message` — bot posts, join/leave/topic noise, deleted messages, and empty text never reach extraction; edited messages are read at their LATEST text. Thread replies count as messages (fetch via `read_thread` when a parent in the window has replies).
5. **Direction split (`slack_capture.classify_direction`):** the user's OWN sent messages are the **primary promise source** (what I promised); messages **naming the user** (mention or name) are the **owed-to-you source**. Everything else is third-party↔third-party chatter — never an open item (the builder refuses it); when such a message still clears the Stage-D capture floor, store it set-aside via `capture_gate.build_observed_event` (Step 3.5's observed tier) so it stays searchable and feeds prep without asking anything.

### Step 3 — Extract commitments per source

Apply the trigger logic from `shared/COMMITMENT_SCHEMA.md` § "Extraction triggers" — the capture floor (Stage D 2026-07):
1. **Clear owner** — an identifiable named person
2. **Clear deliverable** — a specific artifact / decision (not vague)
3. **Real consequence** — someone is waiting, a date depends on it, or dropping it costs something

Below-floor items are skipped (they bury real promises — the rule that cut one live open set 71→33). If `_hq/config/commitment-rules.md` exists, read it BEFORE writing and skip any item matching a user-taught `never-track` pattern.

For each qualifying match in a transcript or email body, prepare a `type: commitment` event in canonical shape. **Stamp `data.origin: "connector"` on EVERY event this scan appends** (COMMITMENT_SCHEMA — origin is required at capture; every item here is extracted from a connector read, never chat-stated; the builders below stamp it in code, hand-prepared transcript/email events stamp it in the dict). **For Sent-pass messages, build the event through `sent_capture.build_sent_commitment_event()` (`shared/scripts/sent_capture.py`) — same shared capture block in code, owner stamped from `resolve_primary_user` (never guessed, Bug #102), the `source_ref` provider-attributed via the seam-resolved provider (pass `provider=` — the work mail job's recorded tag; there is no default: with the job unset or refused the Sent pass says its line and skips), ts backdated to the send time; extract PROMISES only, never completion statements ("just sent the deck" is evidence of doing, not a commissive), and resolve relative due phrases against the MESSAGE's send date. **For Slack messages, build the event through `slack_capture.build_slack_commitment_event()` (`shared/scripts/slack_capture.py`) — it enforces this entire block in code** (Stage-D kind, S2 due-nudge, Stage-E counterparty, pending_review inversion, `source_ref: slack:<permalink>`, ts backdated to the message time) and fails loud on anything the extraction skipped; resolve relative due phrases ("by Friday") against the MESSAGE's date, not the scan date. **Classify `data.kind` at capture (Stage D — REQUIRED; the gate rejects a kind-less commitment on the strict path):** counterparty determinable → `"promise"`; self-owed with no counterparty → `"task"`; scheduling intent → `"scheduling"`; genuinely ambiguous → `"promise"` + `data.pending_review: true`. **Counterparty receipts (Stage E, F5 — REQUIRED when determinable):** populate `data.counterparty_id` (and include it in `person_ids`) with who the deliverable is owed TO / who owes it; when the counterparty is named but has no person record, SHOULD set free-text `data.counterparty_name`. These feed the CRU candidacy gate directly (the Bug #103 recall fix); `requester_id` is retired for NEW writes (readers keep the alias chain forever). **Due-date nudge (S2):** propose a `due` from the source language OR set explicit `data.no_due: true` — undated items go to the weekly triage, not the aging view. Resolve owner names via `aliases.json` to canonical `person_id`. If owner can't be resolved, prepare the event with `owner_id: ""` and surface the unresolved name in the post-scan summary.

### Step 3.5 — Relevance gate: open vs set-aside (v4.6.1 W4c)

Every item that cleared Step 3 is routed by the shared relevance gate
(`shared/scripts/capture_gate.py`) BEFORE it becomes an open commitment.
Resolve the workspace context once per scan — `workspace_capture_context(root)`
— then per item (passing the meeting's/thread's RESOLVED org for the per-org
override via `resolve_capture_mode(root, org_id=…, org_name=…)`):

1. **`classify_capture(data, …)` decides the tier.** Open only when the
   workspace owner is a party (owner or counterparty — id or confident name
   match; self-owed tasks count). Third-party↔third-party items and items
   whose attribution can't be confidently resolved go to the **observed
   tier**: build them with `capture_gate.build_observed_event(...)` instead
   of a commitment event, append them in the same batch. Set aside ≠ dropped:
   they stay searchable, feed call prep, and can be promoted later —
   they just never ask for attention (no count, no triage row, no confirm row).
2. **Caution rail (code-enforced, beats every mode):** anything carrying a
   due date or a money amount ALWAYS lands open — `classify_capture` routes
   it open and `build_observed_event` refuses it.
3. **Modes (the customize layer, `shared/SKILL_CUSTOMIZATION.md` rails):**
   `party-only` (default) / `team-delegation` (also ask about what the team
   commits to) / `track-everything` (everything opens), plus per-org
   overrides ("track everything from [client]; observed-only for networking
   calls"). Read fresh at capture time via the capture_gate helpers — never
   hardcode a mode.
4. **Say what was set aside, by meeting, not by item:** the commit-mode
   summary carries one line per source — "tracked 6 for you, set aside 11 as
   other people's" — never a row per set-aside item. Use the plain phrase
   "set aside" for the observed tier; never say "observed", "tier", or any
   event name to the CEO.

### Step 4 — Dedup before writing

**The vocabulary in this step is yours, not the CEO's (SPEC FIXTRAIN 6.2).** Field names, the file the log lives in, and the counters below are how you do the work. On 09-13 a reprocess chat read this section out loud and the CEO got the log's file name, the matching key as a pair of field names, and a counter variable. None of that answers what they asked. Say the result with the composer in Step 5 and nothing else.

The pair (where it came from, what it says) is what the write refuses on — see the next two paragraphs; you PREVIEW it so your counts are honest. A `type: commitment` event already on the log with the same `data.source_ref` AND the same `data.title` (case-insensitive substring match — first 60 chars) will not be written again, whatever you do. The Slack leg uses the same key, codified — `slack_capture.already_captured(workspace_root, permalink, title)` — with the permalink as the per-message `source_ref` anchor. The Sent pass likewise — `sent_capture.already_captured(workspace_root, message_id, title)` — AND additionally runs each item through `capture_gate.matches_open_commitment()` against the open set (shared non-user party + content-token overlap): a sent restatement of a commitment already tracked from a meeting or a triaged thread MERGES into the existing item (skip the write; count it as merged in the summary) instead of double-tracking. Daily coverage of the same lane is `reconcile-sent`'s sent-promise capture — both writers share these exact dedup layers, so overlap between a backfill and the daily pass is safe by construction. Cross-SOURCE duplicates (the same real promise made in Slack and again in an email) are NOT this step's job: the capture-time semantic dedup layer (`commitment_dedup`, v4.6.0 C4) fires inside the append itself and flags suspects for the confirm flow.

**This is now enforced at the write, not asked of you (CAPTUREONCE1 §2.2, 2026-09-14).** `source_ref_index.check(workspace_root, source_ref=..., title=...)` answers the `(source_ref, title)` question in O(1) off the sidecar index, and the append chokepoint runs the same check over every capture row from every leg — meeting, inbound mail, Slack, sent — before anything lands. Until this build the sentence above was a promise in prose that no code on the meeting leg computed, which is how a re-processed call wrote 13 duplicate rows. Consult it yourself so your preview counts are honest; you cannot make the ledger wrong by forgetting to.

**A meeting processed once writes no new rows at all (M's ruling R4).** A `source_ref` that already carries a `meeting_processed` receipt is refused in full — commitments, decisions and the meeting row — not deduped row by row. A backfill over history therefore re-writes nothing it has written before, and the count you report is the count that landed.

Also skip commitments where the source is already covered by a `commitment_resolved` or `thread_resolved` event for the same `source_ref` — there's no point creating a commitment that's already known to be done. One exception, in code (`capture_gate.capture_cover`, behind `already_captured` and the wrap's `plan_commitment_captures`): a closure of a row ANOTHER message opened covers only that row, so a message that delivers one thing and promises another still gets its new promise captured (cr1#884).

### Step 5 — Dry-run vs commit

**Dry-run mode** — print to stdout (and save a preview to `_hq/scans/COMMITMENT_SCAN_PREVIEW_[YYYY-MM-DD_HH-MM].md`):

```
Here's what I'd add — 14 commitments:

From the Acme Q1 sync meeting:
- They owe you: Mira — send updated pricing deck (due 2026-05-02)
- They owe you: Mira — confirm Q2 launch window (no due date)
- You owe them: review the deck and send feedback (due 2026-05-05)

From the "RE: Acme MSA" email thread:
- They owe you: Aria — return redlined MSA (due 2026-04-30) — already overdue
...

Say "add them" and I'll put these in your tracker. Otherwise nothing changes.
```

(Accept "add them", "add these", or "commit" as the confirmation — but only ever advertise "add them"; never ask the CEO to speak git.)

**Commit mode** — write the whole batch through the Writer Contract's single locked append: `atomic_append_jsonl(events_path, [e1, e2, ...], holder="scan-for-commitments")`, omitting `seq`/`ts` (auto-stamped inside the lock). One call for the whole scan — never per-event appends, never a hand-rolled writer. After the append completes, regenerate `_hq/views/COMMITMENTS.md` (if the views generator exists) and surface a summary:

```
Done — added 14 commitments to your tracker.

- 9 they owe you (5 from Mira, 2 from Aria, 1 from Bowie, 1 from Quinn)
- 5 you owe (3 to Sam, 1 to Mira, 1 to Dustin)
- 2 already overdue (flagged in red in your commitments list)

3 were too vague to call either way — I set those aside for you to look at.
1 was already closed — I left it alone.

Say `triage my commitments` or open your daily Waiting On / My Plate chats to see them.
```

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary.
- Bad: "Want me to show you what I'd add first before I commit anything? (Y/N)"
- Good: "Want me to show you the list first before I add anything? (yes / no)"

**The closing receipt is a composer, not a sentence you write (SPEC FIXTRAIN 6.2 — MANDATORY).** This is the line that leaked on 09-13. Print what comes back and nothing about how the counting was done:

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
import sys
sys.path.insert(0, 'shared/scripts')
from surface_composers import reprocess_receipt
print(reprocess_receipt(added=<n written>, already_had=<n skipped as duplicates>,
                        scanned=<n items read>,
                        source_label='your meetings and mail',
                        workspace='$WORKSPACE'))
"
```

It refuses rather than returning if a label you handed it carries an internal name. The same call closes a whole-day re-process; the counts change, the sentence does not.

**The whole reply goes through one door (SPEC FIXTRAIN v5.31.0 6.1, R-25 — MANDATORY).** A composer gates the sentence it built; it cannot gate the sentences typed after it. Eleven of the thirteen leaks on the v5.31.0 record were exactly that shape — a clean composed answer, then an ungated paragraph naming files, functions, event names and writer ids. The counts are the answer; the mechanism that produced them is not, and it is the sentence after the receipt that has historically named it. So compose everything you intend to post, hand it to `post` ONCE, and print what it returns as your entire reply.

```python
import sys
sys.path.insert(0, "shared/scripts")
from surface_composers import post
# `composed_text` is `reprocess_receipt`'s return, in this same run -
# relay it, never retype it. The door vouches a relay LINE FOR LINE
# against what a composer here actually returned, so a sentence you
# wrote yourself cannot ride in as one. Nothing here is the CEO's own
# typed text, so no rows are named; where a section IS composed around
# their words it passes `customer_rows` and the door reads the words
# off those rows itself (see the undo receipt in workspace-manager).
print(post(whole_reply, surface="scan-for-commitments", workspace=workspace_root,
           relayed=composed_text))
```

`relayed` is the composer's own return, and the door checks it twice: for PRESENCE, IN ITS OWN ORDER (paraphrasing it instead of relaying it is a refusal, not a style — and so is shuffling its lines or repeating one of them: a relay is the composer's return, not its ingredients) and for ORIGIN — every line of it must be a line a composer returned in THIS same run, and the check is in full: one unvouched line refuses the whole post. There is no share of a turn a caller may claim as already-checked. `customer_rows` is how a reply says it was composed around the CEO's own words: you name the ROWS (by seq, or by row id) and **the door reads their customer-typed fields off the book itself**. There is no argument for the words — you cannot tell this door what they typed, only which of their rows to go and read, and a call with no `workspace` declares nothing at all. **Be exact about what a declaration does**: it blanks the declared fragment out of the copy the INTERNAL-NAME classes read — `_hq/` paths, data-file and module names, script names, build codes, the vocabulary roster and the record counter — which is most of this gate, so it is not something to hand yourself. Record ids and the absolute-path scan read the whole text whatever was declared. Everything undeclared is this product's own words and is scanned in full. `post` raises rather than returning, and nothing is caught. **If it refuses, post the composer's return on its own** — it is already gated, and the paragraph that could not pass is the paragraph that should not have been written; **if even that refuses, post `surface_composers.refused_line(<surface>)` and nothing else** — one honest sentence that it could not put the answer together, with the phrase offered again. **There is no sentence after it.**

**On a merged seat, the composer and the door run as ONE form (cr1#1141; the form is cr1#1005 part 3's).** Through the workspace door each helper runs in its own process, so `reprocess_receipt` and `post`, run there separately, never meet, and every relay is refused; `post` is on neither door list at all. Do not call them separately there. Render the combined form with `plan run_writer` and run what it prints: it runs the composer and `post`, with the composer's return as the relay, in one process. `composer_args` are the composer's own: `added` (required), `already_had`, `scanned` as whole numbers and `source_label` in words. The door refuses any argument it reads as a path (one that starts with a slash or a drive letter, or names a folder), so name no file or folder in them. `before` and `after` are the only sentences you add, and they are scanned like every other line. On a seat whose files are local, nothing changes: run the block above.

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"name": "surface_composers:compose_and_post", "args": {"workspace_root": "<WS>", "surface": "scan-for-commitments", "composer_args": {"added": 0, "already_had": 0, "scanned": 0, "source_label": "your meetings and mail"}, "after": ""}}'
```

Print its `result.text` as the entire reply. `result.posted` says which of the three answers it is (`whole`, `composer_only` when your added sentences could not pass, `refused` when even the composer's return could not); the fallback is already done, so there is nothing to retry and no sentence after it. If the door itself refuses the form (`ok` is false), say nothing of why: run `surface_composers:refused_line` with `{"surface": "scan-for-commitments"}` through `plan run_helper` and print its `result` alone.

---

## Step 6 — Recovery & rollback

If the user reviews the result and decides the scan produced bad data ("too many false positives", "wrong owner attribution"): **close the bad commitments with resolved events.** Walk events.jsonl back, identify the bad commitments by `source_skill: "scan-for-commitments"` and the timestamp window, and emit a `commitment_resolved` event for each with `data.evidence: "scan-for-commitments rollback YYYY-MM-DD"`.

**Recommended:** dry-run first (Step 5). The cost of running the scan twice is small; the cost of polluting events.jsonl with bad commitments is meaningful.

---

## Triggers

```
"scan for commitments"
"backfill commitments"
"populate commitments"
"extract commitments from history"
"why don't I have any commitments"
"commitments are empty"
"commitments not showing up"
"where are my commitments"
"rebuild commitments from history"
"historical commitment scan"
"one-time commitment backfill"
"scan slack for commitments"
"extract commitments from slack"
```

Does NOT fire on:
- "log a commitment" → workspace-manager
- "show me my commitments" → just navigate / open commitments-tracker
- "follow up" → follow-up-ritual
- "process meeting" → meeting-notes (which now writes commitments per-meeting going forward)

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

## Gotchas

- **Don't run on a stale Granola token.** If the connector returns transcript-not-found for half the meetings, the scan will look like it succeeded on what it could read but silently skip the rest. The audit (Step 1) should flag if many source_refs are unreachable.
- **Owner resolution depends on `aliases.json`.** If a meeting attendee uses a nickname that's not in aliases yet (e.g., transcript says "Mir" but entities.json has "Mira Sample"), the commitment will land with `owner_id: ""` and need manual fixup. Surface these as a list at the end so the user can add aliases and re-run (re-running is idempotent — already-extracted commitments won't be re-written).
- **Don't infer commitments from meeting summaries alone.** The `meeting` event's `data.notes` field is often a 1-line summary, not the full transcript. Pull the actual transcript via Granola MCP — that's where commitment language lives. Skipping the MCP pull is what caused the v2.7.13/14 implicit-extraction failure to begin with.
- **Don't over-extract from "we should" / "we could".** These are discussion artifacts, not commitments. The schema doc lists qualifying vs disqualifying patterns — read it once per scan run.
- **Slack: the permalink is the dedup anchor — fetch it, never synthesize it.** Use the permalink the connector returns for the message. A hand-built channel+ts URL that differs from the connector's spelling breaks idempotency (the same message re-captures on every scan).
- **Slack: casual chat reads as commitment language.** "I'll take a look" / "on it" in Slack usually isn't a deliverable. The Stage-D capture floor (owner + deliverable + consequence) applies with full force — when in doubt in Slack, the answer is skip. Emoji-only replies, reactions, and acknowledgments are never commitments.
- **Sent mail: your own quoted words come back at you.** Reply chains quote the user's earlier messages; extracting from quoted text re-captures an old promise under a NEW message id, which defeats `(source_ref, title)` dedup. Extract from the newly-written portion only — the restatement match is the backstop, not the plan.
- **Sent mail: promises, not completions.** "Just sent the deck" / "attached is the report" is evidence of DOING (reconcile-sent's matcher closes on it), not a commissive. Only forward-looking promises open items.
- **Slack: direction is not attribution.** The direction split decides which messages to READ; the owner still comes from the language. "Can you send me the deck by Friday?" in the user's OWN message is owed-to-you (the counterparty owes it), not a user promise.

---

## What It Doesn't Do

- Does not open third-party↔third-party items from ANY source — only what the user promised or is owed becomes an open commitment (plus team items in team-delegation mode, and anything carrying a due date or money). The rest is stored set-aside per Step 3.5 — kept, searchable, promotable, silent.
- Does not send, post, or react in Slack — read-only, ever.
- Does not add a Slack schedule — the Slack leg runs inside this skill's explicit trigger only; the existing daily inbox/commitments cadence covers surfacing (a dedicated Slack schedule is a future product decision, not this skill's call).
- Does not extract from raw text the user pastes — that's `meeting-notes` (paste-fallback path).
- Does not auto-resolve commitments — resolution events are written by `follow-up-ritual` (when a meeting closes one) or by the user explicitly clicking ✓ done in the daily Waiting On / My Plate widgets (CTS1; dispatched through apply-choices).
- Does not run on a schedule — explicit-trigger only. The whole point is "one-shot bulk fix."
- Does not modify or remove existing events. Append-only.
- Does not invent commitments where the source language is ambiguous. If in doubt, skip and surface as "ambiguous candidate" in the conflict log.

---

## Connected Tools

- Transcript fetch — resolved via `tool_discovery.meeting_notes_tool` (the meetings job only, cr1#1877 slice 3a); never hardcoded per-installation UUIDs (Rule 21 native parity).
- Mail thread fetch — resolved via `discover_mail_thread_fetch_tool(tools, declared=connector_config.declared_backend("email"))`. Native Gmail (`get_thread`) or Outlook (`get_conversation`).
- Mail search (the Sent pass, v4.6.2) — resolved via `discover_mail_search_tool(tools, declared=connector_config.declared_backend("email"))`; the **in-sent-since-floor** intent compiled per provider by `connector_adapters/mail.py` (Gmail operators, Outlook folder query, Superhuman structured filter — never named here). Absent = the Sent pass doesn't exist; present-but-failing = one honest line, scan continues (skip-not-fail).
- Slack reads — resolved via `discover_chat_tool(tools, operation, declared=<the chat job's row>)` (read-only: channel history, threads, channel/user search, profiles). Absent = the Slack leg doesn't exist; present-but-failing = one honest line, scan continues (skip-not-fail).
- `_hq/data/events.jsonl` — append-only writer
- `_hq/data/aliases.json` — read-only (owner resolution)
- `_hq/data/entities.json` — read-only (user_id resolution)
