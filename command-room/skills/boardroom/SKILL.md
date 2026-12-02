---
name: boardroom
surfaces: both
description: "Put one subject — a plan, deal, hire, or pricing change — to a board of independent perspectives and get back the conflict map: where the seats disagree and why. Fires on: 'convene the board on [subject]', 'boardroom', 'what would my board say about [subject]', 'run this by the board', 'board review of [subject]', 'C-suite take on [subject]', 'quick board take'; setup via 'configure my board', 'set up my board', 'show my board'. Each seat is its own subagent reading its own workspace slice, blind to the others; seats are archetypes or imported Advisor Profiles. Does NOT fire on 'stress test' / 'pre-mortem' (stress-test — single-lens failure mapping), 'decision memo' (decision-memo-composer), 'build the board pack' (retired, cr1#552), or 'forge my advisor profile' (advisor-export)."
---

## Entity-resolve + canonical-helper enforcement

When the subject names a project, person, or org ("board review of the Acme acquisition", "convene the board on the [project]"), you MUST resolve that scope through `shared/scripts/entity_resolve.py::resolve_all(workspace_root, query)` before loading its context — never substring-grep entities.json directly. See `shared/ENTITY_RESOLVE_PROTOCOL.md`. If the subject is a free-form plan with no named entity, skip resolution and work from the pasted text.

## Skill Boundary (v2.1)

- **Use boardroom for:** multi-lens evaluation of ONE subject. Many perspectives, one thing → a conflict map.
- **Use `stress-test` for:** single-lens failure-mode depth on one plan (pre-mortem / inversion). One lens, deep.
- **Use `decision-memo-composer` for:** structured tradeoff between 2–4 named options with weighted criteria.
- **Use `decision-log`'s revisit mode for:** re-examining a past decision against new signal (formerly `decision-revisit`).
- **The board pack is retired** (cr1#552): a `build the board pack` ask hears one line from workspace-manager; `memo-writer` (board update) is the reporting artifact now, not deliberation.
- **Use `advisor-export` for:** forging / importing the Advisor Profile persona packs that boardroom can seat as guest directors.

## Personification Contract

Before composing the board memo, read `shared/PERSONIFICATION.md` and call `shared/scripts/personification.py::get_brain_name(workspace_root)`. The document header below the title uses:

```
Board Review · {Subject}
Convened by {brain_name} for {first_name} · {Date}
```

`{first_name}` comes from `entities.json` `workspace.user_first_name`; `{brain_name}` defaults to `"Penelope"`. This is NOT a voice-composer skill — seat verdicts are archetypal reasoning, not the operator's writing voice, so Voice Calibration (Gate 14) does not apply. The byline carries the personification; the analysis stays formal.

## Writer Contract (substrate-native)

Before writing to any workspace file, read `shared/WORKSPACE_API.md`. All writes use the atomic helpers — no raw `open(path, "w")`.

**Primary writer for:**
- `board_convened` event appended to `_hq/data/events.jsonl` via `shared/scripts/atomic_write.py::atomic_append_jsonl` (omit `seq` — the append gate auto-stamps it; never pre-compute via `next_seq`). Shape: `{subject, scope_project_label, seats[], verdicts[], conflicts[], asks[], artifact_path}`. Seats list each seat's `{name, type}` where type ∈ `archetype` | `persona`. Sole writer of `board_convened`.
- The board memo `.docx` at `[Project]/deliverables/BoardReview_[Topic]_[YYYY-MM-DD].docx` (or `_hq/notes/BoardReview_[Topic]_[YYYY-MM-DD].docx` with no project scope — the one home for documents with no project). Per CONTRACT Rule 27 the deliverable is `.docx`, never `.md`. Surface it as an H2 clickable link via `shared/scripts/brief_path.py::get_brief_artifact_url()`.

## Deliverable Render Gate (GATE1 — MUST, P1.9)

This skill produces a `.docx` deliverable. It MUST be produced through the canonical chokepoint — no exceptions:

- **Render ONLY via `shared/scripts/brief_writer.py` `make_brief(brief_kind="board_review", ...)`** (eyebrow "BOARD REVIEW"). That single call runs the output-contract gate (required sections: Subject & framing / Verdicts / Conflict map / Per-seat detail / The board's asks), the voice-tell gate, and the post-render leak scan, in that order, BEFORE the file is written.
- **NEVER hand-roll a `.docx`** with the generic docx skill, `python-docx` directly, or docx-js — those paths bypass every gate.
- **NEVER create, render, copy, upload, or update the board review — or any part, derivative, or restatement of it ("the conflict map", "one seat's verdict", "a summary") — through Claude Docs (the built-in docs / artifact page), Google Docs, Google Drive, or ANY other document/file connector** (Slides, Sheets, Notion, OneDrive, Dropbox: the ban is on the connector delivery path, not one vendor's API quirk). It fails twice at once: the connector path bypasses every gate above, AND a connector-created file lands at that connector's default location with no folder control — for a Google Doc, and for a parentless Drive upload of the canonical `.docx` itself, that is My Drive root, not the project's `deliverables/` folder (the 2026-07-24 root-drop incident). Not exceptions: "for mobile", "for sharing", "so I can send it to the real advisor this seat is modeled on", "as a copy alongside the canonical file" — **nor a direct instruction**: "put the board review in a Google Doc" is a request this gate refuses, not an override. Hand back the canonical file's link. Seat verdicts read as attributed positions — an ungated copy of a persona seat's reasoning is the worst thing in this workspace to lose folder control of.
- **NEVER answer a board review with a chat-only draft** unless the user explicitly asks for no file — and then flag that the gates only run on the rendered file.
- **Detectability:** `make_brief` emits a `gate_ran` audit event; a boardroom fire that yields a document with no `gate_ran` event for that turn is a flagged bypass. Pass `workspace_root`.
- The bench config at `_hq/data/skill_config/boardroom.json` via `shared/scripts/skill_config_writer.py` (`save_skill_config` / `load_skill_config` / `wipe_skill_config`). Emits `skill_first_run_configured` / `skill_reconfigured`.

**Reads from:**
- `_hq/data/skill_config/boardroom.json` — the configured bench (falls back to the default five archetypes if unconfigured).
- `_hq/data/advisors/*.json` via `shared/scripts/advisor_profile_writer.py::list_advisors()` — available persona seats (imported or locally-modeled colleagues). This is the consumer half of `advisor_profile_imported` / `advisor_profile_modeled`.
- `_hq/data/events.jsonl` — `board_convened` events (its own, for `board history` / `reconvene`); `decision` / `decision_superseded` events on the subject (the skeptic seat); `commitment` events (the COO seat's load check); financial events. **Read via the org-scoped reader, never a raw load** (PGUARD1): `from events_io import load_events_org_scoped; events, skipped = load_events_org_scoped(workspace_root)` — the account-scope mask and personal-lane drop apply by design, so no seat ever reasons from a reclassified personal account's history or a personal reminder.
- `_hq/data/entities.json` — project + person context; `workspace.user_first_name`.
- `_hq/intel/*.md` — captured intel on the subject (the strategy seat).
- QuickBooks MCP — P&L / cash / AR aging for the CFO seat when connected.
- Project context (`PROJECT_BRAIN.md`, `SESSION_NOTES*.md`) when the subject references a project.

**Conflict boundary:** sole writer of `board_convened` and of `boardroom.json`. No writes to `entities.json` / `aliases.json` / advisor packs (those belong to people-crm and advisor-export respectively). Deliverable file + one event append + config write only.

## What It Doesn't Do

- Does NOT model seats on real people by default. Default seats are functional archetypes. A real person only enters the board as an explicitly imported/modeled Advisor Profile via `advisor-export` — never inferred silently from your contacts.
- Does NOT decide for you. It maps where independent lenses agree and conflict and surfaces the board's asks. Logging a decision is a separate, offered step (`decision-log`).
- Does NOT run on a schedule. It's an explicitly-invoked deliberation; the parallel-subagent cost is too heavy to fire unattended.
- Does NOT exceed six seats. Beyond six the verdicts blur and the conflict map loses signal — setup caps the bench at six (archetype + persona seats share the cap).
- Does NOT put the operator's writing voice in the memo. Seats reason archetypally; the memo is formal analysis.

## How to Use

```
"convene the board on the Q3 pricing change"
"what would my board say about hiring a Head of Sales now"
"run this by the board: <paste a plan>"
"board review of the Acme acquisition"
"quick board take on raising the seed now"      # skips Round 1
"configure my board"  /  "change my board"  /  "show my board"
"what did my board say about pricing"  /  "board history"   # read-back, no new convene
```

## How It Works

### Setup (first convene, or "configure my board") — "show, then tune"
On the very first convene with no `boardroom.json`, do NOT interrogate first: run with the **default five archetype seats** and append a one-time footer offering to tune the bench. The default bench:

| Seat | Mandate | Substrate slice (read blind to other seats) |
|---|---|---|
| CFO | Can we afford it; what does it do to cash and margin? | QuickBooks MCP; financial events |
| COO | Can we execute this with current load? | open `commitment` events; stalled-project signal; project status |
| Customer voice | What does this do to revenue and how customers experience us? | people-crm records; dormant-customer cadence; recent transcripts on the topic |
| Independent director (skeptic) | Where does this contradict what we said before; what's assumed without evidence? | `decision` / `decision_superseded` events; prior `board_convened` |
| Strategy | Does this position us well 12–24 months out? | `_hq/intel/*`; BUSINESS_CONTEXT; competitive signal |

On `configure my board` / `change my board`: load current bench, let M drop seats, sharpen a mandate, rename, add from the seat library (CTO/product, General Counsel/risk, CPO/people, Brand/comms), or **add a persona seat** from any advisor in `list_advisors()`. Cap six. Save via `save_skill_config`. `show my board` renders the current bench read-only; `reset my board` wipes the config.

### Round 1 — the grilling (skippable)
**Load the widget tool before anything else** (`shared/CHAT_ACTION_WIDGET.md` § Finding the widget tool first): on the merged and half-merged seats it is deferred, and a listed deferred tool counts as present; ToolSearch loads it, its setup tool runs first, then the relay.

Each seat reads its substrate slice and asks **its single hardest question** — the one M would least want asked. All questions surface together in one widget rendered via `shared/scripts/chat_output_renderer.py::render_chat_output_widget()` and posted via `widget_transport.render_and_persist` → `show_widget` (`transport["html"]` as `widget_code`) per `shared/CHAT_ACTION_WIDGET.md` § Transport — never markdown numbered actions — each with an answer field, plus one widget-level **`skip all`** action (canonical bulk verb — displays "Skip all"; the intro line above the widget says "answer any, or skip all to go straight to verdicts"; dispatch in apply-choices' `boardroom` source entry). The user answers inline, selectively, or skips all. The trigger `quick board take on` skips Round 1 entirely.

### Round 2 — verdicts (parallel subagents)
One subagent per seat, launched in parallel, each receiving: the subject, M's Round 1 answers, its mandate/temperament, and read instructions for **its slice only**. Seats never see each other's output — blind independence is the point; it prevents the harmonization drift single-pass roleplay produces. A **persona seat** additionally receives its Advisor Profile pack as its character sheet and reasons as that colleague would, applied to *this* workspace's real numbers. Each seat returns:
- **Position:** Support / Oppose / Conditional — condition stated as something verifiable.
- **Evidence:** 2–3 specific data points from its slice (named amounts, dates, commitments, decisions).
- **The one thing:** what this seat would force before proceeding.

For stated-opinion grounding on a persona or referenced advisor, pull from recent transcripts via `transcript-search` (the same mechanism `decision-memo-composer` uses) rather than assuming.

**Numeric verification (R6 — `shared/SUBAGENT_VERIFICATION.md`).** A seat's Evidence is qualitative reasoning plus the ids/refs it read; it is NOT a trusted total. Before any figure a seat cites reaches the synthesis or the memo, re-derive it in code through the canonical helper — commitment counts via `commitment_state.commitment_counts`, delivered-work counts via `value_receipt.compute_value_receipt`, event recency via `event_time.event_time`, financials from the QuickBooks MCP directly. A blind subagent tally is exactly what produced the −70%/−"1 of 11" errors this gate exists to stop; the seat says "sales commitments are piling up," the code says "37 open."

### Synthesis
A final pass over all verdicts builds the **conflict map**: each disagreement, the underlying assumption driving each side, and the 2–3 questions the board would require answered before a green light. This is the core of the deliverable, not the per-seat essays. Every number that survives into the conflict map or the memo is the code's (per the numeric-verification gate above), never a seat's hand-count.

### Chains (offered, never auto-fired)
- Genuine A-vs-B surfaced → "Take this to a decision memo" (`decision-memo-composer`, pre-seeded with options + the seats' criteria).
- One seat flags a dominant failure mode → "Stress test this" (`stress-test`, pre-seeded with the mode).
- M proceeds and states a decision → "Log it" (`decision-log`, with the board memo as the rationale link).

## Output

1. A **chat summary**: the verdict line per seat (Support/Oppose/Conditional) + the conflict map headline + the board's asks. No internal IDs, phases, or jargon (leak-clean per `shared/CHAT_ACTION_WIDGET.md`).
2. The **board memo `.docx`** — rendered through `make_brief(brief_kind="board_review", ...)` per GATE1 above — surfaced as an H2 clickable link via `shared/scripts/chat_output_renderer.py::doc_headline_link()` over `brief_path.py::get_brief_artifact_url()` — never plain-text path narration. Memo sections (sync rule: mirrors `output_contract_validator.py` `RULES_BY_KIND["board_review"]` — edit both or neither): Subject & framing → Verdicts (table) → Conflict map (the core) → Per-seat detail → The board's asks.
3. One `board_convened` event appended to the substrate.

**File card first (CONTRACT Rule 3, owner ruling 2026-11-03).** Every file this turn made, this document included, comes back in the chat as a file card before the summary and before any link: call `SendUserFile` with the file and `display: "render"` (load it through the host's tool search when it is not in the tool list yet; a tool that has to be loaded is present, not absent). On a merged seat the card tool runs in this chat and cannot read the customer's computer, so stage the landed file into this session's own scratch first (the device staging tool, or the staged copy `plan_delivery` makes) and card that copy; never hand the card tool a path on the customer's computer, and never paste the file's bytes as text. Only where this chat has no file-card tool at all does the link or the saved-to line stand in for the card, and then `deliverables.card_absent_line()` is said once, in plain words, under it. A path in words is not delivery.

## Narration leak scan (CUT-C item 8 — MANDATORY on every composed line)

Widget bodies are scanned inside `widget_transport.render_and_persist`; the PROSE this skill composes around them is not, unless this step runs. Before posting any sentence you composed — an ack, a header, a summary, a pointer, a "why" line — run `validate_chat_output(<the text>)` from `chat_output_renderer.py` (`shared/scripts/`). It raises `LeakDetectedError` on a raw id (`person_NNN`, `project_NNN`, `org_NNN`, a `cmt_` / `bp_` / `pcand:` wire id), an event or field name, a file name or path, or a score. ABORT the post and rewrite the sentence with the entity's name (`narration_names.humanize(text, narration_names.name_index(<WORKSPACE>))` is the one substitution). NEVER catch the error and post anyway. Text relayed byte-exact from a driver or the transport is already scanned and is not re-composed.

## Craft: how you decide (cr1#1391)

A craft file is how you, or your firm, decide, as numbered rules. On EVERY run, load yours through the read door, one call, with `"subject_ids": []` (add the project or business id the decision is about when the resolver returned one):

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"subject_ids": [], "task": "boardroom", "workspace_root": "<WS>"}, "name": "craft_recall:craft_for_task"}'
```

Apply the rules in `result.files` in the order given (yours first, then your firm's). Cite every rule the output used: pass their `cite_id`s to the helper and paste each of `result.lines` as one bullet of the `Sources:` section.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"cite_ids": ["<cite_id>", "<cite_id>"], "workspace_root": "<WS>"}, "name": "craft_recall:cite_rules"}'
```

No file loaded, or no rule used: the turn says nothing about craft.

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

> Put one subject — a plan, deal, quarter, hire, pricing change, or product direction — to a board of independent perspectives and get back the conflict map: where the seats disagree and why, because that's where the blind spots are. Each seat runs as its own subagent reading its own slice of your substrate (financials, commitments, decisions, customers, intel), blind to the others, so the views argue from evidence instead of improvising. Seats are functional archetypes by default (CFO, COO, customer voice, skeptical independent director, strategy) and can be customized; a seat can also be a real colleague's imported Advisor Profile so your board includes how they'd actually think. Use when the CEO says 'convene the board on', 'boardroom', 'what would my board say about', 'run this by the board', 'C-suite take on', 'board review of', 'quick board take on'. Setup: 'configure my board', 'set up my board', 'change my board', 'show my board'. DOES NOT fire on 'stress test' / 'pre-mortem' / 'poke holes' (stress-test — single-lens failure-mode mapping), 'help me decide between' / 'decision memo' (decision-memo-composer — structured A-vs-B tradeoff), 'build the board pack' (retired, cr1#552 — workspace-manager says so), 'what did we decide' (decision-log retrieval), or 'forge my advisor profile' / 'import advisor profile' (advisor-export — produces the persona packs this skill seats).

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
