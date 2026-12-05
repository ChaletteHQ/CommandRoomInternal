---
name: dormant-customer-scan
surfaces: both
description: "Surface the customers who have gone quiet relative to their own historical cadence — before the CEO finds out from a revenue report. Fires on: 'which customers have gone dark', 'who went dark', 'dormant customer scan', 'who hasn't replied in a while', 'quiet customers', 'sessions by client', plus 'tune dormant-customer-scan'. Threads lens (formerly thread-resurrection): 'warm threads to revive', 'what conversations went quiet', 'threads I dropped', 'thread resurrection'. Computes per-relationship cadence baselines in code, ranks by cooling severity with evidence, and offers one-tap re-engagement drafts; honors learned suppressions and per-person cadence overrides. Does NOT fire on 'who should I reach out to this week' (relationship-moves — the ranked action pack that CONSUMES this detection), 'draft an email to [name]' (email-writer), or 'balance check' / 'my white space' (retired Balance phrases — workspace-manager; personal ties are never customers)."
---

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## Entity-resolve + canonical-helper enforcement (mandatory, v3.13.8+)

If the scan is invoked with a name-bearing trigger ("dormant scan for [name's customers]"), you MUST call `shared/scripts/entity_resolve.py::resolve_all(workspace_root, query)` first to resolve the named scope. For the cadence-break computation, call `shared/scripts/cru_match.py::load_open_commitments` if you need open-commitment cross-reference — do NOT hand-roll an events.jsonl scan — and keep the confirmed half via `cru_match.split_pending_review(...)` (INTAKE: an unconfirmed extraction must not push a customer up or down the cadence ranking). See `shared/ENTITY_RESOLVE_PROTOCOL.md` for the full contract.

## Skill Boundary (v2.1)

- **Use dormant-customer-scan for:** proactive detection of cadence breaks — three lenses, one skill. The **people lens** (this scan) ranks people/orgs the CEO should reach out to; the **threads lens** (`## Mode: threads`, formerly `thread-resurrection`) finds specific conversations that died mid-step. A person can be active while a thread died, and vice versa. The **sessions lens** (`## Mode: sessions`, cr1#1018) counts sessions by client from the sessions ledger; it runs no scan.
- **Reads from:** `_hq/data/events.jsonl` (canonical Tier 1 source per `references/SOURCE_OF_TRUTH.md` — compute cadence directly from interaction/meeting events per person via `event_references_person` from `cru_match.py`, NOT from the `_hq/views/RELATIONSHIPS.md` projection, which is regenerated lazily by insight-generator and may be stale) + `_hq/data/entities.json` for people/org records + Gmail/Slack for recency confirmation.
- **Does NOT draft outbound messages itself** — it surfaces the list; the top-3 `draft re-engagement` widget taps (EXEC1) dispatch through apply-choices to `email-writer` / `follow-up-ritual`, which do the drafting (lazy — nothing exists in Gmail until a further click there). If the CEO says "scan for dormant customers and draft re-engagement emails," this skill produces the list, then hands off the same way.

## Writer Contract

This skill reads the work mail job and the chat job during scans to confirm recency (a refused or unset job is skipped with its line, never replaced by another connector). Every new inbound from a flagged dormant thread emits an `interaction` event tagged as a re-activation signal per `shared/PASSIVE_CAPTURE.md`. No raw message text is persisted — summary + source_ref only.

---

# Dormant Customer Scan

**For:** CEOs with a portfolio of recurring customers who know some have gone quiet but can't keep it in their head. Productizes the "aha" moment Bo hit when Intel surfaced Acme Co.

## What It Does

Scan CRM, email history, and meeting notes for customers whose cadence has broken relative to their own historical pattern. Produce a ranked list with enough context that the CEO can pick up the phone or send a note today.

Each dormant customer gets: last-touch date, cadence baseline, gap vs baseline, historical revenue, last interaction summary, suggested re-engagement angle. One markdown file. Scannable in under 2 minutes.

Runs on demand. Also schedulable weekly as a recurring surface — the hook line for the Beta Tier retainer is "every week Claude tells you who's gone dark."

## First-Run Personalization (SPEC FRP1)

This skill adopts the First-Run Personalization Protocol (`shared/FIRST_RUN_PROTOCOL.md`). All
three decisions are **show-then-tune (STT)** — the scan runs first, then one-tap changes are
offered. Read config through `get_config` — never the raw file.

```python
# Run the Access preamble first (CONTRACT Rule 22 v6, the block in shared/WORKSPACE_ACCESS.md): it resolves $PLUGIN_ROOT, exports CR_ENV, and cds there.
import sys; sys.path.insert(0, "shared/scripts")  # valid because cwd == $PLUGIN_ROOT per the preamble above
from skill_config_writer import get_config, save_skill_config, wipe_skill_config, is_configured

DEFAULTS = {
    "threshold": "2x_30d",      # 2x_30d (2x cadence AND 30-day floor) | 1.5x | 3x
    "revenue_weighting": True,  # weight the ranking by historical revenue
    "watch_list": True,         # keep a persistent watch-list across scans
}
cfg = get_config(workspace_root, "dormant-customer-scan", DEFAULTS)
```

`threshold` sets the cadence-break sensitivity. `revenue_weighting` weights the ranked list by
historical revenue when True. `watch_list` keeps a persistent across-scan watch-list when True.

**Mode dispatch (5 modes):**

| Mode | Trigger | Behavior |
|---|---|---|
| **Sessions** | "sessions by client", "sessions by client last month" | the sessions lens (`## Mode: sessions` below): one ledger call and its text. No scan, no live-contact check, no config write, no first-run footer; it never counts as this skill's first fire. |
| **Detect** (default) | "who went dark", "dormant customer scan" | run the scan with `cfg`. On the FIRST fire only (`not is_configured(...)`): a run that saves (a scheduled scan, or the owner's "save it") calls `save_skill_config(workspace_root, "dormant-customer-scan", DEFAULTS)` BEFORE rendering, then appends the first-run footer. A question runs on `DEFAULTS` in memory, saves no settings and shows no footer (cr1#1558), so the first run that saves is still the first fire. |
| **Show settings** | "show dormant-customer-scan settings" | render current config in plain English; no scan. |
| **Tune** | "tune dormant-customer-scan" | pre-filled re-questionnaire OR freeform (table below) → `save_skill_config(..., is_reconfigure=True)` → re-run scan. |
| **Reset** | "reset dormant-customer-scan to defaults" | `plan run_writer` naming `skill_config_writer:reset_skill_config` with `{"skill_name": "dormant-customer-scan", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local: `reset_skill_config(workspace_root, "dormant-customer-scan")`); say its `line` → next fire is a first-fire again. |

**The first-run block (footer of the chat surface — the widget carries the top-3 ask block per EXEC1 below; this settings footer is plain chat text under it):**

> *First time scanning for dormancy. I set 3 defaults: **I flag a customer once they've been
> quiet twice as long as their usual gap (and at least 30 days)** · **ranked by revenue** ·
> **I keep a watch-list between scans**. Say "tune the dormant scan" to change any, or just
> tell me ("be more sensitive" / "don't weight by revenue").*

The footer renders exactly once ever (`is_configured` gate).

**Freeform tune (natural language → config):**

| User says | Config change |
|---|---|
| "be more sensitive" / "flag them sooner" | `threshold = 1.5x` |
| "be less sensitive" / "only the really cold ones" | `threshold = 3x` |
| "don't weight by revenue" | `revenue_weighting = False` |
| "rank by revenue again" | `revenue_weighting = True` |
| "turn off the watch-list" | `watch_list = False` |
| "keep a watch-list" | `watch_list = True` |

After applying: `save_skill_config(..., is_reconfigure=True)` + re-run scan + confirm in one line.

## How to Use

```
"Who went dark?"
"Dormant customer scan"
"Scan for dormant customers"
"Who haven't I heard from?"
"Quiet customers"
"Customer dormancy check"
"Customers who stopped responding"
"Sessions by client last month"       → the count per client, from the sessions ledger
```

Optional scope modifiers the user might pass:
- "last 60 days" / "last quarter" — override the default dormancy window
- "top 20 customers" — limit to revenue tier
- "excluding [customer]" — if there's a reason one is intentionally quiet

## How It Works

### MUST-language preamble (v3.13.7+ — live-check enforcement gate)

Before surfacing ANY dormancy flag — whether to the .docx report or the chat summary — you MUST overlay live mail + calendar signals on the substrate cadence math via the shared canonical helper.

> **No customer may be flagged dormant from substrate-only data. You MUST call `shared/scripts/live_contact_check.py::live_contact_check()` for every flagged candidate and respect its merged `last_contact_iso`. If the live check shows a recent touch the substrate missed, the customer is NOT dormant — drop the flag.**

> **MAILTRUST1 (2026-07-29): the live check is still a single read, and dormancy is a NEGATIVE claim.** A full-content per-thread fetch came back one message short on 2026-07-29 — any one read proves presence, never absence. Before a dormancy flag stands, corroborate the mail side with a second, differently-shaped query (a broad all-mail recency sweep — never another sender-scoped search; the sender-scoped shape went stale in the same incident), via `shared/scripts/mail_absence.py::corroborate_absence` where thread-scoped. If the two reads disagree, the customer is not flagged — report that the reads disagreed instead.

**REL1 — emit the normalized dormancy signal (AFTER the live-check gate).** Only on a run that saves (a scheduled scan, or the owner's "save it"): a question emits none, and its candidates live in the answer alone (cr1#1558). For every candidate that passes the live check and stays dormant, also call `shared/scripts/dormancy.py::emit_dormancy_signal(workspace_root, entity_id=<org/person id>, entity_type='org' or 'person', gap_days=<current gap>, baseline_days=<12-month median gap>, source_skill='dormant-customer-scan')`. The ranked .docx report is unchanged — this is an ADDITIVE shared signal so relationship-moves reads one normalized dormancy story per relationship. **BAL1 D1.1(3) — personal-tie skip at this emit gate:** never emit for (or report on) a PERSON whose record carries `tie: "personal"` — personal ties are the Balance surface's lane, never a customer signal. Absent `tie` = work (back-compat); only the explicit `personal` value skips. **ORGSCHEMA1 — account-owner skip at the same gate (DORMSCOPE1, cr1#170):** before ranking, ask `dormancy:outreach_scope` once through the door (`python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "dormancy:outreach_scope"}'`, rendered by `plan run_helper`; in-shell on a seat whose files are local, `dormancy.outreach_scope(workspace_root)`). It resolves this workspace's primary user through `primary_user` and applies `org_writer.outreach_eligible` to every org, answering `eligible_org_ids`, `skipped_org_ids` and `skipped_person_ids`. Never emit for (or report on) an org or person in the skipped lists: those are someone else's accounts to chase, and ranking them produces confidently wrong outreach in any multi-operator workspace. Absent `account_owner` = unclaimed, ranks normally. When the answer's `user_resolved` is false nobody is skipped and its `line` is said once in the report, never silently. Never resolve the user yourself and never pass an empty id.

This closes Bug #28 from Session-22 testing: Northstar Partners/Lyra was flagged as 44-days-dormant from substrate, while a Calendar event 31 days ago existed but had never been written to events.jsonl. Real CEO-trust miss ("you told me to chase someone I literally met with"). The helper unified dormant-customer-scan with the Pulse chat's own dormancy scan (Bug #5) — same call site, same merge math. LIFECYCLE1 retired that chat, so this skill is now the primary person-dormancy detector; the shared helper and its MUST-language are unchanged and every future detector still routes through them.

If the live-check helper isn't available (sandbox / connector failure), you still must NOT silent-fall-through to substrate-only flags. Surface the gap honestly in the report ("I couldn't check live email/calendar just now, so these flags are from saved history only — double-check before reaching out").

1. **Locate the customer list.**
   - Priority: CRM connector (HubSpot/Salesforce if installed) > `_hq/CUSTOMERS.md` > **entities.json fallback (v3.13.6+)** > email thread analysis.
   - **entities.json fallback:** if no CRM and no `_hq/CUSTOMERS.md`, fall back to `_hq/data/entities.json` orgs where `relationship_type ∈ {client, prospect, portfolio_company}`. Treat each as a customer for the dormancy scan. The user's onboarded org graph IS the customer list when no explicit one exists. Pre-v3.13.6 this fallback was missing — workspaces with fully-modeled org records still got the "I don't have a customer list" prompt.
   - If still no customer list (no CRM, no `_hq/CUSTOMERS.md`, and entities.json has zero customer-typed orgs), ask: "I don't have a customer list to work from yet. Point me at one — your CRM, a customer list file, or a spreadsheet — and I'll scan from there."
2. **Build the cadence baseline** for each customer.
   - For each customer: find all historical touchpoints (emails sent/received, meetings held, Slack threads, deliverables shipped)
   - Compute their typical inter-touch gap (median days between interactions over the last 12 months)
   - A customer with a 14-day baseline who hasn't been touched in 45 days is more dormant than one with a 90-day baseline at day 100
3. **Live-check overlay (v3.13.7+ — required before any flag).** For every candidate that the cadence math would flag, run `shared/scripts/live_contact_check.py::live_contact_check()`:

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
   # Once per fire — resolve the mail + Calendar tool IDs. Pass workspace_root:
   # it is how the DECLARED mail backend reaches the seam (MAILSEAM2). Without
   # it, a workspace with two mail connectors live-checks the wrong inbox and
   # every candidate reads as dormant.
   cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"tools": [<every tool name this run lists, deferred ones included>], "workspace_root": "<WS>"}, "name": "live_contact_check:discover_live_check_tools"}'
   # Per candidate — after invoking those MCP tools to fetch latest Gmail + Calendar touchpoints
   cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"external_signals": {"calendar_detail": {"event_url": "<event link>", "title": "<event title>"}, "calendar_last_iso": <ISO date in quotes, or null>, "gmail_detail": {"subject": "<subject>", "thread_url": "<thread link>"}, "gmail_last_iso": <ISO date in quotes, or null>}, "person_id": "<primary contact person id>", "window_days": <baseline_days x 2>, "workspace_root": "<WS>"}, "name": "live_contact_check:live_contact_check"}'
   # If result['last_contact_iso'] is more recent than your substrate-only date,
   # DROP THE FLAG. The customer is not dormant.
   ```

   Paste what each prints and run that: the read door runs `live_contact_check:discover_live_check_tools` and `live_contact_check:live_contact_check` beside the data (DORMDOOR1, cr1#316). The first `result` is the lookup (`mail_search_tool_id`, `calendar_tool_id` and their failed reasons); each later `result` is one candidate's merged answer (`last_contact_iso`, `source`, `sources_failed`). On a seat whose files are local the same two functions run in this shell, `discover_live_check_tools(tools, workspace_root=workspace_root)` and `live_contact_check(workspace_root, person_id, external_signals=..., window_days=...)`, and answer the same. `ok` false is a stop, never a hand retry.

   - For org-level candidates with multiple known contacts, run the helper for each primary contact and take the freshest result. Substrate is the org's last_interaction; live signals are per-person on the org. Most-recent across the org wins.
   - Record per-candidate which sources_failed; surface in the report so the user sees partial-signal vs full-signal flags.

4. **Flag dormancy.**
   - Default threshold: current gap > 2x baseline AND current gap > 30 days
   - If user passed an override ("last 60 days"), use that instead
   - **The gap is computed from the live-check-overlay date (Step 3), NOT from substrate alone.**
5. **Enrich each flagged customer.**
   - Last-touch date + last-touch summary (from Granola or email subject line)
   - Historical revenue (from CRM or `_hq/CUSTOMERS.md` if annotated)
   - Last deliverable or proposal sent
   - Suggested re-engagement angle — pull from: known recent news (web search their company), last unresolved thread ("you owed them a pricing answer in February"), anniversary triggers, or a generic check-in if nothing specific
6. **Rank.**
   - Sort by (historical revenue × dormancy score), descending
   - Top 20 in the primary list, rest in an appendix
7. **Write the report: only when asked, or on a scheduled run (cr1#1558).** A question ("who went dark", "who has gone quiet") gets its answer in the chat: the headline below and the top of the ranked list, inline, ending with one line offering the file: "Say save it for the report." Make the report only when the owner says "save it" or "make the report", or asks for a document outright, or on a scheduled scan that makes one. Making no file also skips this step's file card, the visual pass and the exemplar check, which all follow a save. **A question writes nothing to the folder (cr1#1558):** no report, no quiet-customer notes (REL1), no scan record (step 8) and no settings. "Save it" records the run with the report: the notes, the scan record and, on a first fire, the settings. When a report is asked for:
   - Save to `_hq/dormant/DORMANT_SCAN_[YYYY-MM-DD].docx` (per CONTRACT Rule 27 — no .md deliverables). Route through `shared/scripts/brief_writer.py` for layout consistency — that route is mandatory, not a preference (DOCFENCE1):
     - **NEVER hand-roll the report** with the generic `anthropic-skills:docx` skill, `python-docx` directly, or docx-js. Those paths bypass every gate and ship a substandard or PII-leaking scan (the v3.20.0 failure mode) — and this report is a list of named customers with revenue attached, which is exactly what the leak scan exists to catch.
     - **NEVER create, render, copy, upload, or update the report — or any part, derivative, or restatement of it ("the top ten", "a summary") — through Claude Docs (the built-in docs / artifact page), Google Docs, Google Drive, or ANY other document/file connector** (Slides, Sheets, Notion, OneDrive, Dropbox: the ban is on the connector delivery path, not one vendor's API quirk). It fails twice at once: the connector path bypasses every gate, AND a connector-created file lands at that connector's default location with no folder control — for a Google Doc, and for a parentless Drive upload of the canonical `.docx` itself, that is My Drive root, not `_hq/dormant/` (the 2026-07-24 root-drop incident). Not exceptions: "for mobile", "for sharing", "so sales can work the list", "as a copy alongside the canonical file" — **nor a direct instruction**: "put the dormant list in a Google Sheet" is a request this gate refuses, not an override. Hand back the canonical file's link.
   - Return file link (when a report was made) + 1-line headline ("12 customers have gone quiet. Top 3 by revenue: Acme Co ([amount], last touch 89 days ago), Northstar Partners ([amount], 67 days), Acme Logistics ([amount], 52 days).")
8. **Write the scan receipt (v4.5.2 R1 — REQUIRED on every run that saves: a scheduled scan, or the owner's "save it"; a question writes none, cr1#1558).** The dogfood found this scan surfacing 4 dormant accounts and leaving zero substrate trace (FINDINGS F-57) — the next scan couldn't dedup its own nags and value receipts couldn't count the work. One line via the canonical helper: `from receipts import log_receipt; log_receipt(WORKSPACE_ROOT, "dormant-scan", fired_via="manual", surfaced=n_flagged, extra_data={"flagged_entity_ids": [...], "live_check_dropped": n_dropped})` — `"scheduled"` for fired_via when configured as a recurring scan. The `flagged_entity_ids` list is what the next scan reads to avoid re-nagging.
9. **A refused record is said (cr1#615).** When the scan receipt or a dormancy signal answers `ok: false`, say its `line` once, beside the scan's answer, and keep the answer. Never reply as if it saved. The refusal names only the record that was refused: never say the scan's records "didn't save" when other records from this run did (cr1#1558, where five quiet-customer notes landed while the answer said nothing saved).
10. **Say what this run wrote, in one line (cr1#1558).** A question writes nothing, so it has no line. A run that saves (a scheduled scan, or the owner's "save it") ends its answer with one plain line naming every write, counted from the door's answers and never estimated: the quiet-customer notes (each dormancy signal whose answer was `ok: true` with a seq; one with no seq wrote nothing), the scan record (the receipt, when it answered `ok: true`), the report (the saved file), and the settings saved on a first fire. For example: "Saved to your folder: 5 quiet-customer notes, this scan's record and the report." A record that was refused leaves this line and is said by step 9. Nothing written means no line. The Sessions lens writes nothing and says nothing here.

**The door holds a question to it (cr1#2386).** On a question, put `CR_RUN_MODE=question` at the front of every `plan` command itself (`cd "$PLUGIN_ROOT" && CR_RUN_MODE=question python3 shared/scripts/workspace_access.py plan ...`), never as an `export` in an earlier call: each tool call can be a fresh shell, and a mode set there is gone by the `plan` line, so the run would record as before. The door then refuses a record or a first-fire settings save with "Not recorded: this was a question, so nothing was saved." Say that line as it is, once, beside the answer. A scheduled run or the owner's "save it" never sets it.

## Executive Output Standard (EXEC1, v3.20.0+)

Inherits `shared/EXECUTIVE_OUTPUT_STANDARD.md`. Pass `make_brief(brief_kind="dormant_scan", ...)` an `exec_header`:
- **verdict** = the headline total at stake: *"An amount of historical revenue has gone quiet across 12 customers."* (only the dollar part that quantify can derive, never an estimate; if no revenue is annotated, verdict states the count + cadence, no fabricated dollar).
- **changed / decide / needs** = what shifted since the last scan · the one customer worth calling today · the one-tap re-engagement to approve.
- **Subsumes** the old prose `## Summary` line ("Looked across [N]…") — that line is REPLACED by the exec header, not added on top (net length must not increase).

**Header tile band (SPEC OUT1 §4):** the FIRST section of the .docx (immediately under the exec header) is a stat-tile band — pass it as a section with a `tiles` list: **$ at stake** (sum of the annotated/quantify-derived revenue across the ranked customers) · **dormant** (count of ranked customers) · **trending quieter** (count whose gap is widening but not yet over threshold). Values come from the SAME computation that builds the ranked list — never a second pass, never a prose re-count. Drop-empty (F-60): if no revenue is annotated anywhere, DROP the "$ at stake" tile (never a zero-dollar or estimated frame); the dormant-count tile always has data. A tile whose datum is genuinely unknown is omitted; a real zero renders.

**Ranked-report layout (SPEC OUT2 §4 — this scan is one of the four ranked-report surfaces; contract in `shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The ranked report").** This skill ALREADY carries the contract's pieces — align, don't duplicate: the tile band above IS the contract's tile summary band (item 1); each ranked customer entry maps to the scored row (item 2) as rank (list position) · name (customer + org) · quantify tag (historical revenue + gap vs baseline, substrate-derived only) · why-now (the suggested re-engagement angle citing real evidence) · action (draft re-engagement). Nothing new to render — this paragraph exists so the four ranked-report skills read as one system.

**Top-3 one-tap (element 4 ASK block / one-ask-surface):** the top-3 dormant customers each get a one-tap `draft re-engagement` action (already in CANONICAL_ACTIONS; draft-never-send preserved per the Writer Contract). On the widget surface the widget IS the ask block — no prose twin.

**Quantify (element 3):** per-item dollar tags come from `quantify.money_time_tag` (or the annotated `_hq/CUSTOMERS.md` revenue), never an estimate.

**Exemplar anchor (SPEC OUT8).** Before composing, load the kind's structural exemplar — `exemplars.get_exemplar("dormant_scan", workspace_root)` (`shared/scripts/exemplars.py`) — and anchor STRUCTURE on it: section order, visual placement, proportions (the ranked-report contract above stays authoritative; the exemplar anchors layout within it). Workspace exemplar (`_hq/exemplars/dormant_scan/`) beats the shipped seed; `None` = compose on the layout above, unchanged. **Contract beats exemplar beats default** — an exemplar never licenses skipping the exec header or any gate, and it anchors structure, never facts: no name, number, or claim from the exemplar may appear in the scan. After saving, run `exemplars.scan_docx_for_exemplar_tokens(docx_path, exemplar["text"])`; a finding means exemplar placeholder content leaked — fix the sections payload and re-save AT MOST ONCE (the visual-pass posture, warn-only). When the user gives structural feedback on a delivered scan ("make it like this", reorder/drop a section), capture it with `exemplars.append_structural_correction(workspace_root, kind="dormant_scan", direction=..., section=...)` — capture only; the exemplar itself is updated by the weekly `learning` job's exemplar leg, automatically at the shipped floors and narrated in the morning brief with a one-word undo (`shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The exemplar anchor").

Checklist (binary): header concrete-or-nothing · quantify tag only when non-None · top-3 asks one-tap, reader-actionable, one-surface.

**Visual pass (SPEC OUT2 §3, after the .docx save):** run the render-then-critique pass per `shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The visual pass" — call `shared/scripts/visual_gate.py` `render_preview(<saved path>)`, LOOK at the returned page images against the 7-item checklist (orphaned heading at a page break · empty/placeholder tile · table overflow/wrap damage · cramped spacing · header/footer intact · brand palette applied · chart unreadable / overplotted), fix the sections payload + re-save AT MOST ONCE, then log `visual_gate.log_visual_gate(WORKSPACE_ROOT, doc, rendered, findings, fixed)` either way. `None` from the ladder = no renderer on this machine — log `rendered: false` with a `skipped_reason` and proceed exactly as before (warn-only forever: a finding never refuses a save, and the pass never loops).

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary.
- Bad: "Live lookup unavailable — flags below are substrate-only."
- Good: "I couldn't check live email/calendar just now, so these flags are from saved history only — double-check before reaching out."

## Output

**Deliverable link (CONTRACT Rule 3 — H2 heading link, LAST in the turn):** surface the .docx via `chat_output_renderer.doc_headline_link(label, brief_path.get_brief_artifact_url(absolute_path))` as the final line of the chat response — after the widget/summary and Sources, never interspliced mid-body, never a plain-text path, never a hand-built `computer://` URL. Structure

**File card first (CONTRACT Rule 3, owner ruling 2026-11-03).** Every file this turn made, this document included, comes back in the chat as a file card before the summary and before any link: call `SendUserFile` with the file and `display: "render"` (load it through the host's tool search when it is not in the tool list yet; a tool that has to be loaded is present, not absent). On a merged seat the card tool runs in this chat and cannot read the customer's computer, so stage the landed file into this session's own scratch first (the device staging tool, or the staged copy `plan_delivery` makes) and card that copy; never hand the card tool a path on the customer's computer, and never paste the file's bytes as text. Only where this chat has no file-card tool at all does the link or the saved-to line stand in for the card, and then `deliverables.card_absent_line()` is said once, in plain words, under it. A path in words is not delivery.

```
# Customers worth reaching out to — [YYYY-MM-DD]

[Exec header (EXEC1) replaces the former "## Summary" line:]
**[$X of historical revenue has gone quiet across N customers.]**
CHANGED   [movement since last scan]
DECIDE    [the one to call today, or "Nothing — list is current."]
NEEDED    [approve the top re-engagement draft below, or "Nothing from you."]

## Top 20 to reach out to

### 1. Acme Co: [amount] historical, last touch 89 days ago (their usual: every 21 days)
Last touch: Feb 1 — "Pricing discussion — awaiting your response"
Last deliverable: Q4 renewal proposal (sent Jan 15, no reply)
Suggested angle: You owe them a pricing answer. News: they just announced a funding round Mar 12.
Contact: Aria Sample, aria@example.com, CEO

### 2. [next customer]
...

## Others worth a look
[Compact table of the rest: Name | Revenue | Days since last touch | Their usual cadence]

## Trending quieter — worth watching
[Customers near the threshold — 1.5x their usual cadence — useful early warning]
```

## How M / The CEO Uses It

- **Daily operation:** Run weekly (scheduled). Open the file Monday morning. Work the top 3-5 before lunch.
- **Demo beat:** Live in front of the CEO group: "who went dark" → list appears → "this one's worth an amount and they're 89 days late on a pricing reply" → room reacts. Universal pain, immediate value.
- **Retainer ritual:** Monthly call touchpoint — "let's walk your dormant list." Turns a retainer into a revenue conversation.

## Triggers

- "who went dark"
- "dormant customer scan"
- "scan for dormant customers"
- "customers who stopped responding"
- "who haven't I heard from"
- "quiet customers"
- "customer dormancy check"
- "customer re-engagement scan"
- "sessions by client" (the sessions lens, below)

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

- **Baseline matters more than absolute days.** A 45-day gap is nothing for an annual contract customer. Always compute per-customer baseline.
- **If a customer is new (<90 days of history), skip baseline and flag only if zero touches in 30+ days.**
- **Don't flag customers the user has explicitly paused.** Honor any "excluding [customer]" in the prompt or a `_hq/CUSTOMERS.md` "paused: true" annotation.
- **Suggested re-engagement angles must be specific** when evidence exists. "You owe them a pricing answer" beats "reach out to check in."
- **If no CRM connector and no `_hq/CUSTOMERS.md`, offer to scaffold a customer list** from email/meeting patterns as a one-time onboarding, rather than silently failing.
- **Privacy:** no content from customer emails in the report. Only metadata (dates, subjects, counts) + whatever the user has already annotated in their own files.
- **Don't email them automatically.** Ever. Surface, rank, explain — human decides.

## Scheduling

After first successful run, offer: "Want me to run this every Monday morning and drop it in your briefing?" — use the `schedule` skill to register a weekly task.

## Reliability

When configured as a recurring scan, this skill implements `shared/RELIABILITY.md`. Key rules: skip-not-fail when no CRM connector AND no `_hq/CUSTOMERS.md` exist (there is no skip log, so the scan receipt this skill already writes is the only record; exit clean — never invent a customer list), OOO defers the scan, 60s aggregate scan budget across Gmail / CRM / Granola / Slack with graceful degradation, last-known-good cache at `_hq/caches/dormant-customer-scan-last-good.json` when a connector fails, dedup via `source_ref` hash makes re-running idempotent. If the .docx render fails, deliver the ranked summary INLINE in the chat turn (top 5, same content) and say the report file couldn't be written — never fall back to a `.md` file (CONTRACT Rule 27) and never write outside `_hq/dormant/`.

## What It Doesn't Do

- Doesn't draft re-engagement emails in its own path — the widget's `draft re-engagement` tap hands off to `email-writer` / `follow-up-ritual` (use `one-pager-composer` for a talking-points brief instead of an email)
- Doesn't update CRM records
- Doesn't auto-contact customers
- Doesn't analyze email content — only metadata

## Connected Tools

- **CRM connector** (HubSpot / Salesforce / Pipedrive when available)
- **The work mail job** — touchpoint history
- **Granola MCP** — meeting history
- **Slack** — thread activity
- **Web search** — news / funding / anniversary triggers for re-engagement angles
- **_hq/CUSTOMERS.md** — local customer list + annotations
- **schedule skill** — weekly recurring run

## Mode: sessions, "sessions by client" (the count per client; cr1#1018)

A third lens on the same client activity: how many sessions or meetings each client had over a period ("sessions by client last month", "October sessions by client"). The count comes from the sessions ledger (`shared/scripts/ledgers.py`, rebuilt by the daily `number-ledgers` Maintenance job) in one call, never from a hand count of the log or of the meeting tool, and never from the cadence scan above. Work out the window from the ask: "last month", or no period at all, leaves `start` and `end` null and the answer takes the last calendar month in the workspace's timezone; a named month or range passes its first and last day as `YYYY-MM-DD`. Render this one call with `workspace_access.py plan run_helper --json '<it>'` and paste what it prints, verbatim:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"args": {"end": null, "start": null, "workspace_root": "<WS>"}, "name": "ledgers:sessions_by_client"}'
```

- Render the envelope's `result.text` verbatim. Its first line names the window it counted (`result.window` holds it as `"from"` and `"to"`); then each client with its count and its count by kind, other organisations, how many meetings had no client and how many had no type, and the Sources at the end: each meeting's date, client and title, in plain words. Keep the Sources.
- A meeting with no client is counted as such and never assigned to a client by its title or by a guess.
- When `result.counted_from_log` is true, the text already says in one sentence that it was counted from the log because the ledger was older; keep that sentence, and keep `result.timezone_note` when it is set.
- No money appears in this answer, and the revenue weighting of the cadence scan is not added to it.
- `ok:false` is a stop: one sentence, per the preamble's rule 6.
- The pipeline by stage is pipeline-tracker's ("pipeline by stage"), from the pipeline ledger.

## Mode: threads — "what conversations went quiet" (formerly thread-resurrection)

The second lens of the same scan. The people lens above asks *which person has gone quiet vs their cadence*; this lens asks *which specific live conversation died mid-step*. It was its own skill (`thread-resurrection`) until SKILLMERGE1 (2026-09-03); every phrase it answered routes here, the `dormancy_signal` events it emits keep `source_skill: thread-resurrection` (the persisted vocabulary stays canonical — see `source_skill_compat.FOLDED_SKILL_ALIASES`), and its widget, verbs and writer contract are unchanged. Fires on: 'what conversations went quiet', 'warm threads to revive', 'dead threads worth reviving', 'threads I dropped', 'thread resurrection', 'what conversations went silent', 'threads to revive', 'conversations to restart', 'find warm conversations'.

### Entity-resolve + canonical-helper enforcement (mandatory, v3.13.8+)

Before resolving any person / org / project from loose input in your trigger phrase or arguments, you MUST call `shared/scripts/entity_resolve.py::resolve_all(workspace_root, query)`. Only after the resolver returns NO candidates may you fall back to substring grep — and that fallback MUST be flagged to the user, not silently surfaced as a single result. For commitment / event surface, call `shared/scripts/cru_match.py::load_open_commitments` — do NOT hand-roll an `events.jsonl` scan — passing the org-scoped rows: `load_open_commitments(events_path, events=org_events)` with `org_events` from `events_io.load_events_org_scoped` (PGUARD2 D2), then keep the confirmed half via `cru_match.split_pending_review(...)` (INTAKE — see the Reads bullet below). See `shared/ENTITY_RESOLVE_PROTOCOL.md` for the full contract + rationale (the bug class this closes).

### Lens boundary

- **Use the threads lens for:** finding specific high-context THREADS (email or Slack) that died mid-discussion. The unit of analysis is the thread.
- **Use the people lens (the scan above) for:** finding PEOPLE (or customer orgs) that have gone quiet vs their historical cadence. Different unit of analysis, same skill.
- **Use `follow-up-ritual` for:** post-meeting follow-up after a recent meeting. This skill is for surfacing the old threads that never got followed up on.
- **Use `email-writer` directly** for drafting a one-off email to someone (no thread context).

### Writer Contract (v3.8.0+ — substrate-native)

Before writing to any workspace file, read `shared/WORKSPACE_API.md`.

**Appends to:**
- `_hq/data/events.jsonl` — event type `thread_resurrected` when the user clicks "Draft revival" and the draft is created. Carries `{thread_ref, last_msg_ts, days_silent, revival_draft_event_seq, resurrection_hook}`. The `revival_draft_event_seq` points at the `email_drafted` event the chained `email-writer` invocation produced.
- `_hq/data/entities.json` — `relationship.last_touched_at` bumped on the counterparty record(s) when the revival email is sent.

**Reads from:** All `events.jsonl` reads come from ONE org-scoped load — **read via the org-scoped reader, never a raw load** (PGUARD2 — this skill selects threads and feeds revival drafts; a masked account's thread must never be resurrected): `from events_io import load_events_org_scoped; org_events, skipped = load_events_org_scoped(workspace_root)`, then filter by `type` at the call site. The reader applies the account-scope mask and drops personal-lane rows by design.
- `_hq/data/events.jsonl` — `type == "interaction"` events (the thread activity log, from the org-scoped load) to compute per-thread last-activity and days-silent.
- `_hq/data/events.jsonl` — `type == "meeting"` events (from the org-scoped load) to find meetings whose follow-up emails were never sent (no subsequent `interaction` event with `direction == "outbound"` from the host to attendees in the 7 days after the meeting).
- `_hq/data/entities.json` — for the thread → person → org → project graph. "High-context" means: thread touches an active project OR a high-value person (relationship strength tier 1-2) OR an explicit commitment.
- `_hq/data/events.jsonl` — `type == "commitment"` events with `status == "open"` involving thread participants — via the seam, `load_open_commitments(events_path, events=org_events)` (PGUARD2 D2 — never the no-arg owner form here), confirmed half via `cru_match.split_pending_review(...)` — these get surfaced as "use commitment chase instead" alternative actions. **INTAKE: an unconfirmed extraction can never be that alternative** — the chase path already refuses pending rows in code (`_is_pending_review`), so offering one here suggests an action the system will decline.
- `_hq/data/events.jsonl` — prior `thread_resurrected` events (from the org-scoped load) to avoid re-surfacing recently revived threads.

**Conflict boundary:** sole writer of `thread_resurrected` events. The chained `email-writer` invocation writes the `email_drafted` event.

---

### What the threads lens does

The people lens above finds dormant PEOPLE (relationship cadence breaks). This lens finds dormant THREADS — specific conversations that died mid-step, where reviving the thread is a different action than reviving the relationship.

### What It Does

Scans interaction events to identify threads where (a) the thread has substantive context (multi-turn, project-tagged or commitment-tied), (b) the thread has been silent for 14+ days, and (c) the silence isn't an intentional resolution (no `thread_resolved` event on the thread_ref).

For each candidate thread, surfaces:
- Last message text excerpt + sender
- Attendees + days silent
- Why this thread matters (project, open commitment, high-value person)
- Suggested revival hook tuned to thread context

Ranks by score (commitment-bearing > project-tagged > high-value-person > generic-context). Top 5 in a widget with per-thread action set.

### How to Use

```
"what conversations went silent"
"warm threads to revive"
"thread resurrection"
"threads to revive"
"conversations to restart"
"what's gone quiet that I should restart"
```

Runs on-demand. Schedulable weekly through `change-schedule`.

### How It Works

#### Phase 1 — Load candidate threads

Read `_hq/data/events.jsonl` for `type == "interaction"` events — from the Reads section's org-scoped load (`load_events_org_scoped`), never a raw read; a masked account's threads never enter the candidate pool. Group by thread (Gmail thread-id, Slack thread-ts, or meeting follow-up cluster). For each thread:
- `last_activity_ts` = max(ts of events in thread)
- `days_silent = (now - last_activity_ts).days`
- `direction_of_last_msg` = direction of the latest interaction event
- `attendees` = union of person_ids across events in thread

Filter to `days_silent >= 14` AND no `thread_resolved` event on the thread_ref.

**Live-check gate (MANDATORY — defined here; REL1 below assumes it).** For each surviving thread, call `shared/scripts/live_contact_check.py::live_contact_check()` on the thread's counterparty (same helper and MUST-language as dormant-customer-scan): overlay live Gmail + Calendar signal on the substrate math BEFORE surfacing. If the live check finds a touch newer than `last_activity_ts` (a reply the substrate missed, a meeting on the calendar), the thread is not silent — DROP it and emit no dormancy signal. Substrate-only resurrection pitches for threads that already resumed are the failure mode this gate closes.

**MAILTRUST1 — "went silent" is a negative claim; the live check is still one read.** On 2026-07-29 a full-content thread-fetch was itself one message short, so a clean live check does not prove silence. For any EMAIL thread about to surface as a resurrection candidate, corroborate with a broad recency sweep of a different shape (an N-day recency window scoped across ALL mail, never a sender-scoped search) via `shared/scripts/mail_absence.py::corroborate_absence(thread_fetch, sweep, thread_id=...)`. On `corroborated: False`, do not pitch the thread as silent — either drop it or surface it flagged "my mail reads disagreed on this thread". Slack threads and meeting clusters have no second mail shape; they keep the plain live-check gate.

**REL1 — emit the normalized dormancy signal (absolute tier).** Only on a run that saves (a scheduled scan, or the owner's "save it"): a question emits none (cr1#1558). For each thread that passes this filter (and its live-check), call `shared/scripts/dormancy.py::emit_dormancy_signal(workspace_root, entity_id=<thread_ref>, entity_type='thread', gap_days=<days_silent>, baseline_days=None, source_skill='thread-resurrection')` — null baseline maps to the absolute 14/30/60-day tiers. The legacy `days_silent >= 14` filter is unchanged.

#### Phase 2 — Score for high-context

For each candidate:
- `commitment_score` = +3 if any open commitment event references thread attendees AND mentions thread topic
- `project_score` = +2 if thread is tagged to an active project
- `relationship_score` = +(3 - relationship_tier) — tier 1 person = +2, tier 2 = +1, tier 3+ = 0
- `multi_turn_score` = +1 per turn beyond the third (caps at +3)
- `direction_score` = +1 if the last message was FROM the counterparty (you're the one who hasn't replied; you have leverage to revive)

`total = commitment + project + relationship + multi_turn + direction`

Threshold: `total >= 4` to enter the surface set. Top 5 by score.

#### Phase 3 — Build revival hooks

For each surfaced thread, compose a revival hook tuned to thread context. Every hook is SENDABLE text — a message the user could fire as-is, never a strategy note ("nudge them with X" is a note, not a hook). Hooks must also pass the voice-tell gate — "circle back" / "touching base" are banned phrases:
- Open-commitment thread: "Where did we land on [commitment topic]? Any movement?"
- Project-tagged thread: "Where did we land on [topic]?"
- High-value person thread: "Following up on our [date] conversation — [last-message-paraphrase]"
- Multi-turn died-mid-discussion: "Coming back to your [date] note on [topic] — [reframe]"

#### Phase 4 — Render widget (v3.13.2+ — canonical action widget per CONTRACT Rule 5)

Surface results via `render_chat_output_widget`. Each candidate thread renders as one item with the canonical action set: `draft / resolved / skip` (MLK1 retired `add to my list` — no row emits it). No bracket-style display labels — those crash the renderer's canonical-action validator. Conditional routing for commitment-bearing threads is handled INSIDE the `draft` action's apply-choices dispatch (see "Action semantics" below) — not as a separate per-item verb.

**Email-draft protocol compliance (v3.13.0+ universal scope per `shared/EMAIL_DRAFT_PROTOCOL.md`):** thread-resurrection follows the protocol VIA the chained `email-writer` invocation. The Phase 4 widget surfaces thread-selection (not the email body), so it doesn't directly emit email-shaped metadata. When the user clicks `draft` on a thread item, apply-choices chains to email-writer, which emits the actual email widget per the protocol §3a/§3c (lazy creation, native Gmail / Zapier-threaded send). Both this widget and email-writer's downstream widget meet CONTRACT Rule 5 + the protocol's lazy-creation rules.

**Data view shape (multi-item `all_batch_widget`):**

```python
items = []
for i, thread in enumerate(candidate_threads, start=1):
    counterparty_label = thread["counterparty_display_name"]
    title_clause = thread["thread_topic"]  # e.g., "partnership exploration"
    days_silent = thread["days_silent"]

    # Per-thread context lines (rendered as body_lines)
    body_lines = [
        f"Last from {thread['last_sender_short']}: \"{thread['last_excerpt']}\"",
        f"Last from you: {thread['your_last_topic_summary']}",
        f"Suggested opener: {thread['revival_hook']}",
    ]
    if thread.get("open_commitment"):
        body_lines.append(f"{thread['debtor_short']} still owes you: {thread['open_commitment']['title']} ({thread['open_commitment']['days_past']} days past)")

    items.append({
        "n": i,
        "icon": "💬",
        "name": f"{counterparty_label} — {title_clause}",
        # PROVENANCE — this skill WROTE that `name` (a label, an em-dash and a
        # clause it assembled), so it says so. `name` is normally the user's
        # own words and the renderer exempts it from the internal-vocabulary
        # scan on that basis; a driver template sitting in it must keep facing
        # the full scan, or this skill's own prose gets a silent carve-out.
        "composed_fields": ["name"],
        "context_tag": f"quiet for {days_silent} days",
        "body_lines": body_lines,
        "actions": [
            f"{i} draft",
            f"{i} resolved",
            f"{i} skip",
        ],
    })

data_view = {
    "widget_mode": "all_batch_widget",
    "header": f"{len(items)} conversation{'s' if len(items)!=1 else ''} worth reviving",
    "sub_header": "Pick which conversations to revive — I'll draft each one.",
    "sections": [{"title": None, "count": None, "items": items}],
}
```

**Render + post (same pattern as email-writer Phase 4):**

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
cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_writer --json '{"args": {"name_hint": "thread-resurrection", "persist_dir": "<WS>/_hq/.system/widgets", "wrapper": "fragment"}, "args_file": "<your scratch>/dormant_threads_card.json", "name": "widget_transport:render_and_persist"}'
# Pass the rendered HTML (transport["html"]) to mcp__visualize__show_widget as widget_code (EW2+T, F-15 —
# shared/CHAT_ACTION_WIDGET.md § Transport). Never hand-compose or post-process the HTML.
# Load the widget tool first (shared/CHAT_ACTION_WIDGET.md § Finding the widget tool first): a listed deferred tool counts as present; ToolSearch select:mcp__visualize__show_widget,mcp__visualize__read_me, call read_me, then relay.
```

The data view travels as `{"data_view": <the data view above>}`, written as JSON into THIS SESSION'S OWN scratch on the host that runs the door (never under the workspace) and named by `args_file`, because a card does not survive a pasted command line. Paste what the form prints and run that: the write door runs `widget_transport:render_and_persist` beside the data, because it lands the card's audit page (DORMDOOR1, cr1#316; `shared/CHAT_ACTION_WIDGET.md` § Transport). Relay the envelope's `result.html` exactly as `transport["html"]` is relayed. On a seat whose files are local the same call runs in this shell, `render_and_persist(data_view=data_view, wrapper='fragment', persist_dir='<WORKSPACE>/_hq/.system/widgets', name_hint='thread-resurrection')`, and its `transport['html']` is the same page. `ok` false is a stop, never a hand retry.

**Action semantics** (per `apply-choices`):
- `draft` — kicks off the revival-email composition. Chains to `email-writer` with the thread context + revival hook pre-filled. The email-writer widget posts as the post-Apply surface so the user can edit/send/draft inline. Writes `thread_resurrected` event with `revival_draft_event_seq` pointing at the new `email_drafted` event. **For commitment-bearing threads** (where `open_commitment` was set in the data view), apply-choices routes through `cr-commitments`'s chase-email flow instead — same `draft` verb, conditional downstream. The decision rule is in the apply-choices handler, not the user-facing widget: the user just clicks `draft`, the system picks the right flow.
- `resolved` — writes a `thread_resolved` event. The thread is closed; no revival.
- `skip` — 24h dismissal (`chat_dismissal` event). Re-surfaces on the next thread-resurrection run after 24h.

**Why `draft` covers the commitment-chase case** (per CONTRACT Rule 5 — no improvised action verbs): both flows produce an email draft from the user's perspective. The internal routing (revival hook vs. chase prompt) is plumbing, not UX. Two verbs for the same user-facing outcome would force a choice the user doesn't need to make.

### Output Structure (widget — what the rendered surface looks like)

The widget renders as an action card in chat. Conceptually, what the user sees:

```
3 conversations worth reviving
Pick which conversations to revive — I'll draft each one.

  💬 1.  Bo Sample — partnership exploration
        Quiet for 23 days
        Last from Bo: "Let me think about the structure and revert"
        Last from you: discovery questions about their distribution
        Suggested opener: Bo — where did we land on the structure question? Any movement?
        [Draft]  [Resolved]  [Skip]

  💬 2.  Rio Sample — investor intro thread
        Quiet for 31 days
        Last from her: intro to 2 partners at Northstar Partners
        Last from you: thank-you reply
        Suggested opener: Rio — those Northstar intros are still warm on my side. We just landed [new traction] — worth me pinging them with that?
        [Draft]  [Resolved]  [Skip]

  💬 3.  Sam Sample — Acme Co pilot
        Quiet for 18 days
        Last from Sam: "let me get back to you with the brief"
        Last from you: kickoff scope outline
        Suggested opener: Sam — any movement on the pilot brief?
        Sam still owes you: pilot brief (11 days past)
        [Draft]  [Resolved]  [Skip]
```

The bracket-style button labels above are illustrative — the actual rendered display labels come from the renderer's `_action_display_label` (e.g., `draft` → `Draft`, `skip` → `Snooze (1 day)`).

**Output guard:** no internal tokens, paths, event names, or version numbers in anything the CEO sees — vocabulary per `shared/VOICE_CALIBRATION.md` § Plain-language glossary. In this widget the customer-facing noun is "conversations" (email/Slack threads may be called "threads" only when literally naming an email or Slack thread).
- Bad: "Pick which threads to revive — thread_resurrected event will be written."
- Good: "Pick which conversations to revive — I'll draft each one."

### DOES NOT

- Auto-send revival emails. Always drafts to the work mail job's Drafts; user reviews and clicks Send.
- Re-surface a thread within 30 days of the last `thread_resurrected` event for it.
- Touch threads with `thread_resolved` events (those are explicitly closed).
- Surface threads where the user's last message was unanswered for less than 14 days (that's too early — would harass).

## Narration leak scan (CUT-C item 8 — MANDATORY on every composed line)

Widget bodies are scanned inside `widget_transport.render_and_persist`; the PROSE this skill composes around them is not, unless this step runs. Before posting any sentence you composed — an ack, a header, a summary, a pointer, a "why" line — run `validate_chat_output(<the text>)` from `chat_output_renderer.py` (`shared/scripts/`). It raises `LeakDetectedError` on a raw id (`person_NNN`, `project_NNN`, `org_NNN`, a `cmt_` / `bp_` / `pcand:` wire id), an event or field name, a file name or path, or a score. ABORT the post and rewrite the sentence with the entity's name (`narration_names.humanize(text, narration_names.name_index(<WORKSPACE>))` is the one substitution). NEVER catch the error and post anyway. Text relayed byte-exact from a driver or the transport is already scanned and is not re-composed.

## Routing (full trigger corpus)

The complete trigger family and fences for this skill, relocated verbatim from the pre-v4.5.1 description (the routing metadata is budget-capped by the platform; routing correctness is enforced mechanically by tests/triggers.yaml). Everything below remains binding at fire time.

> Surface the customers who've gone quiet relative to their own historical cadence — before the CEO finds out from a revenue report. Scans CRM, email, and meeting notes for cadence breaks, produces a ranked list with last-touch date, gap vs baseline, historical revenue, and a suggested re-engagement angle for each. Use when the CEO says 'who went dark', 'gone dark', 'customers have gone dark', 'which customers have gone dark', 'dormant customer scan', 'dormant customer', 'who haven't I heard from', 'who hasn't replied', 'hasn't replied in a while', 'quiet customers', 'customer dormancy check', 'customers who stopped responding'. Runs on-demand or as a scheduled Monday task. Also handles first-run personalization settings — use when the CEO says 'tune the dormant scan', 'tune dormant scan', 'tune dormant-customer-scan', 'show dormant scan settings', 'show dormant-customer-scan settings', 'reset dormant scan to defaults', 'reset dormant-customer-scan to defaults'. DOES NOT fire on 'follow up with [customer]' (email-writer — plain outbound draft; 'follow up on that call' is follow-up-ritual) or 'show me my customer list' (that's a tracker/RELATIONSHIPS.md read, not a scan). DOES NOT fire on 'who should I reach out to' / 'relationship moves' / 'weekly outreach' (that's relationship-moves — the ranked, pre-drafted action pack; this skill is the raw detection report it consumes).
>
> Threads lens (formerly thread-resurrection, folded in SKILLMERGE1 2026-09-03) — surface conversations (email threads, Slack threads, meeting follow-ups) that went silent but had high-value context worth reviving. Use when the CEO says 'what conversations went silent', 'what conversations went quiet', 'warm threads to revive', 'dead threads worth reviving', 'threads I dropped', 'thread resurrection', 'threads to revive', 'conversations to restart', 'what's gone quiet that I should restart', 'find warm conversations'. Reads interaction events (org-scoped), cross-references entities.json and open commitments, writes thread_resurrected events on revival action. DOES NOT fire on 'follow up with [name]' (email-writer — plain outbound draft; meeting-shaped follow-ups are follow-up-ritual) or 'show my open threads' (workspace-manager).
