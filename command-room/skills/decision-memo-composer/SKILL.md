---
name: decision-memo-composer
surfaces: both
description: "Walk through a structured tradeoff between options and produce a decision memo .docx — framing, options, weighted criteria, comparison, recommendation. Fires on: 'decision memo on [topic]', 'decision memo for [topic]', 'help me decide between [A] and [B]', 'tradeoff analysis', 'choose between [options]', 'compare [A] vs [B] for [decision]'. Interactive criteria weighting with the CEO, evidence pulled from the workspace where entities are named, one-tap chain to stress-test for the inversion pass, and 'log decision' on the way out. Does NOT fire on 'we decided X' / 'what did we decide' (decision-log — logging/retrieval), 'revisit the [topic] decision' (decision-log — its revisit mode), 'deal memo on [target]' (single-opportunity evaluation), or 'convene the board' (boardroom). Owns the named forms above; cedes a bare `memo` — no topic, no options — to the app's own document route."
voice_block_last_refreshed: 2026-05-19
calibration_level: default
template_version: 1.0.0
---

## Deliverable Render Gate (GATE1 — MUST, v3.20.x)

This skill produces a `.docx` deliverable. It MUST be produced through the canonical chokepoint — no exceptions:

- **Render ONLY via `shared/scripts/brief_writer.py` `make_brief(brief_kind="decision_memo", ...)`.** That single call runs the output-contract gate (B3 — required sections, no blank comparison cells), the voice-tell gate (B2), and the post-render leak scan, in that order, BEFORE the file is written.
- **The file is BUILT in this session's scratch and LANDED in the workspace by the access layer (SPEC_NIGHTM2 §5, `shared/scripts/deliverables.py`).** The render call returns where the document is on the CUSTOMER'S OWN COMPUTER — the path you handed in, byte for byte, on a seat where the plugin and the folder share a filesystem, and the customer's own spelling on the merged seat. Link THAT RETURN and pass THAT to any receipt: never a path you re-derive or re-spell yourself, and never the landing's `landed_path`, which on a merged seat names the mount this run reads through and opens nothing on their machine. When you know the workspace folder's absolute path on their computer — a scheduled chat is given it, and `get_device_info` returns it — export it as `CR_DEVICE_WORKSPACE` before the call and the returned path is absolute; without it the return is the folder-relative path, `pc_path_unknown` is set, and you say where the document went in words with no link at all. When the layer cannot reach the folder the call raises `deliverables.DeliveryRefused`: say its one sentence — it is chosen for that reason and it is the whole answer — and stop. Nothing was written anywhere, so there is nothing to clean up and no second way to save it.
- **NEVER hand-roll a `.docx`** with the generic `anthropic-skills:docx` skill, `python-docx` directly, or docx-js. Those paths bypass every gate and ship substandard, voice-violating, or PII-leaking documents (the v3.20.0 failure mode).
- **NEVER create, render, copy, upload, or update the memo — or any part, derivative, or restatement of it ("the comparison table", "the recommendation", "a summary") — through Claude Docs (the built-in docs / artifact page), Google Docs, Google Drive, or ANY other document/file connector** (Slides, Sheets, Notion, OneDrive, Dropbox: the ban is on the connector delivery path, not one vendor's API quirk). This is the same severity as the hand-rolled-`.docx` ban and fails twice at once: the connector path bypasses every gate above, AND a connector-created file lands at that connector's default location with no folder control — for a Google Doc, and for a parentless Drive upload of the canonical `.docx` itself, that is My Drive root, not `[Project]/deliverables/memos/` (the 2026-07-24 root-drop incident). Not exceptions: "for mobile", "for sharing", "so the team can weigh the options with me", "as a copy alongside the canonical file" — **nor a direct instruction**: "put the tradeoff in a Google Doc" is a request this gate refuses, not an override. Hand back the canonical file's link. The weighted criteria are the memo's argument — a connector copy strips the gates that checked them.
- **A Claude Doc produced anyway is exported into the folder (DOCS1 D-2, 2026-09-24).** When the host's built-in docs skill made a page despite the document-routing rule, the page is not the deliverable and is not left as the only copy: discover the docs seam with `tool_discovery.discover_docs_tool(<the tool ids visible in THIS session>, "export")` — never a remembered tool id; `None` means no docs tools in this chat, say so in one line and stop — then call the discovered tool for that doc's ONE tab with `format: "docx"` (a doc with several tabs: `read` the doc first and take the tab that holds the document). Put the payload — `{"doc_ref": "<the doc's link>", "kind": "decision_memo", "title": "<the doc's title>", "content_base64": "<what the export returned>", "format": "docx", "workspace_root": "<WS>", "project": "<the project folder name>"}` — as JSON into THIS SESSION'S OWN scratch (never under the workspace; a document does not survive a pasted command line — the same carrier the prep's payload uses) and land it through the WRITE door: `plan run_writer` naming `deliverables:export_claude_doc` with `args_file` pointing at that file. Its answer names the file by `rel` and carries `opener_line` — print that verbatim — and `receipt_row`, which you append through `plan append_jsonl` to `_hq/data/events.jsonl` (ONE `deliverable_landed` row; `null` means the same doc was exported inside the window and the file was refreshed in place — append nothing). The doc itself stays where it is: the product never deletes what it did not make. The gates above still bind — an exported doc is a copy of what the composer already said, landed where the workspace can see it, not a second render.
- **NEVER answer a deliverable request with a chat-only draft.** "Just give me a quick tradeoff" is still a decision-memo request — produce the `.docx` through `make_brief`. Only if the user explicitly says "draft it in chat, don't make a file" do you skip the file — and then say plainly that the gates only run on the rendered file, and offer to produce it.
- **Detectability:** `make_brief` emits a `gate_ran` audit event recording which gates ran. A fire of this skill that yields a document with NO `gate_ran` event for that turn is a flagged bypass (an inferior path was substituted). Pass `workspace_root` to `make_brief` so the event lands in substrate.
- **Visual pass (SPEC OUT2 §3, after every save):** run the render-then-critique pass per `shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The visual pass" — call `shared/scripts/visual_gate.py` `render_preview(<saved path>)`, LOOK at the returned page images against the 7-item checklist (orphaned heading at a page break · empty/placeholder tile · table overflow/wrap damage · cramped spacing · header/footer intact · brand palette applied · chart unreadable / overplotted), fix the sections payload + re-save AT MOST ONCE, then log `visual_gate.log_visual_gate(WORKSPACE_ROOT, doc, rendered, findings, fixed)` either way. `None` from the ladder = no renderer on this machine — log `rendered: false` with a `skipped_reason` and proceed exactly as before (warn-only forever: a finding never refuses a save, and the pass never loops).

If anything below seems to contradict this gate, THIS GATE WINS.

## Skill Boundary (v2.1)

- **Use decision-memo-composer for:** structured tradeoff analysis between 2-4 options. Forward-looking — you have a decision pending and need to think it through.
- **Use `decision-log` for:** CAPTURING a decision you've already made.
- **Use `decision-log`'s revisit mode for:** revisiting a past decision based on new signal (formerly `decision-revisit`).
- **Use `memo-writer` for:** non-decision memos (scope docs, strategy memos, board updates, position papers).
- **Use `stress-test` for:** mapping how a single existing plan could fail (pre-mortem). Different verb from "choose between options."

## Personification Contract (v3.13.8.4+)

Before composing the .docx decision memo, read `shared/PERSONIFICATION.md` and call `shared/scripts/personification.py::get_brain_name(workspace_root)`. The document header (below the title) uses the shape:

```
Decision Memo · {Title}
Prepared by {brain_name} for {first_name} · {Date}
```

where `{first_name}` comes from `entities.json` `workspace.user_first_name` and `{brain_name}` defaults to `"Penelope"`. No additional name references inside the analysis — the byline carries the personification; the memo content stays formal.

## Writer Contract (v3.8.0+ — substrate-native)

Before writing to any workspace file, read `shared/WORKSPACE_API.md`.

**Primary writer for:**
- `[Project]/deliverables/memos/DecisionMemo_[Topic]_[YYYY-MM-DD].docx` — the structured tradeoff memo. Per CONTRACT Rule 27 (no .md deliverables) the output is `.docx`.

**Appends to:**
- `_hq/data/events.jsonl` — event type `decision_memo_drafted` with `{topic, primary_thread_id, options[], weighted_criteria, recommendation, source_decision_ids[], source_intel_ids[], artifact_path}`. Distinct from `memo_drafted` (which memo-writer emits) — this event is structured tradeoff specifically, with the comparison matrix captured.
- **On the `decide [text]` click** → chains to `decision-log` which writes the canonical `decision` event with the memo .docx as rationale link. Mirrors memo-writer's v3.7.1 auto-fire pattern.

**Reads from:** All `events.jsonl` reads come from ONE org-scoped load — **read via the org-scoped reader, never a raw load** (PGUARD2 — the decision memo is a shareable .docx artifact): `from events_io import load_events_org_scoped; org_events, skipped = load_events_org_scoped(workspace_root)`, then filter by `type` at the call site. The reader applies the account-scope mask and drops personal-lane rows by design.
- `_hq/data/entities.json` — project context if a project is referenced.
- `_hq/data/events.jsonl` — `type == "decision"` events on the topic (from the org-scoped load). Surfaces "you already decided X about Y on Z" so the memo doesn't re-litigate settled ground.
- `_hq/data/events.jsonl` — `type == "commitment"` events to surface current load (affects feasibility of "hire now" / "ship now" options) — filter the org-scoped load, or pass it through the seam: `load_open_commitments(events_path, events=org_events)` (PGUARD2 D2 — never the no-arg owner form here), then keep the confirmed half via `cru_match.split_pending_review(...)` (INTAKE — the memo is a shareable .docx; overstating current load off unconfirmed extractions argues a decision on a guess).
- `_hq/intel/*.md` — captured intel on the topic (e.g., for a hiring decision, any captured intel on the role / market).
- `_hq/data/entities.json` people-crm records of trusted-advisor people + their stated opinions on the topic from past 1:1 transcripts (via `transcript-search` invocation if needed).
- This skill's Voice Block + `shared/VOICE_CALIBRATION.md`.

**Customer voice-block override (B1):** before drafting, read `_hq/voice/voice-block-decision-memo-composer.md` if it exists — it supersedes the skill's default register (the docs-and-deliverables Voice Block in the shared calibration layer — `shared/VOICE_CALIBRATION.md` + the workspace's calibrated blocks; this file carries no `## Voice Block` section of its own) section-by-section (override sections replace same-named defaults; absent sections fall through). The universal banned-phrase list still applies except where the override's Taboos explicitly carve out an item. Staleness reads the override's `Last refreshed:` first.

**Also reads (SPEC OUT2 §5):**
- `_hq/data/skill_config/decision-memo-composer.json` — first-run knobs, via `skill_config_writer.get_config` (see First-Run Personalization below).
- `_hq/custom/decision-memo-composer.md` — SCL1 standing customization preferences, via `skill_custom_writer.load_directives` (absent → defaults). See the Customization (SCL1) section below.

**Also writes (SPEC OUT2 §5):** `_hq/data/skill_config/decision-memo-composer.json` on first fire, tune, and reset — always via `skill_config_writer` (`save_skill_config` / `wipe_skill_config`), never a raw file write.

**Conflict boundary:** sole writer of `decision_memo_drafted` events. Chained `decision-log` invocation writes the canonical `decision` event (no direct write here).

---

## First-Run Personalization (SPEC FRP1)

This skill adopts the First-Run Personalization Protocol (`shared/FIRST_RUN_PROTOCOL.md`). Both
decisions are **show-then-tune (STT)**. Read config through `get_config` — never the raw file.

```python
# Resolve the plugin root first (CONTRACT Rule 22). Bash preamble:
# Run the Access preamble first (CONTRACT Rule 22 v6, the block in shared/WORKSPACE_ACCESS.md): it resolves $PLUGIN_ROOT, exports CR_ENV, and cds there.
import sys; sys.path.insert(0, "shared/scripts")  # valid because cwd == $PLUGIN_ROOT
from skill_config_writer import get_config, save_skill_config, wipe_skill_config, is_configured

DEFAULTS = {
    "criteria_persistence": "always_ask",  # always_ask (Phase 2 walks the weights, pre-filled — today) | reuse_last
    "weight_display": "show_math",         # show_math (weighted-score row shown — today) | hide
}
cfg = get_config(workspace_root, "decision-memo-composer", DEFAULTS)
```

- `criteria_persistence = "reuse_last"`: for a decision TYPE (hiring / pricing / vendor / build-vs-buy)
  that already has a prior `decision_memo_drafted` event, reuse that memo's criteria + weights without
  re-asking — the memo states them plainly and the widget's `edit` action remains the escape.
  `"always_ask"` is today's Phase 2 flow (pre-filled, you confirm).
- `weight_display = "hide"`: the Comparison matrix keeps the star scores but drops the weighted-score
  row and the percentage column from Criteria & weights (the math still runs — it's display-only).
  `"show_math"` is today's rendering.

**Mode dispatch (4 modes):**

| Mode | Trigger | Behavior |
|---|---|---|
| **Detect** (default) | "decision memo on…" | compose with `cfg`. On the FIRST fire only (`not is_configured(...)`): `save_skill_config(workspace_root, "decision-memo-composer", DEFAULTS)` BEFORE rendering, then append the first-run footer after the .docx link. |
| **Show settings** | "show decision-memo-composer settings" | render current config in plain English; no memo. |
| **Tune** | "tune decision-memo-composer" / "tune decision memos" | pre-filled re-questionnaire OR freeform (table below) → `save_skill_config(..., is_reconfigure=True)`. |
| **Reset** | "reset decision-memo-composer to defaults" | `plan run_writer` naming `skill_config_writer:reset_skill_config` with `{"skill_name": "decision-memo-composer", "workspace_root": "<WS>"}` as its args (in-shell on a seat whose files are local: `reset_skill_config(workspace_root, "decision-memo-composer")`); say its `line` → next fire is a first-fire again. |

**The first-run block (footer — after the .docx link):**

> *First time building a decision memo for you. I set 2 defaults: **I'll walk the criteria weights
> with you each time** · **the scoring math stays visible in the memo**. Say **"tune decision
> memos"** to change either, or just tell me ("reuse my criteria for vendor decisions" / "hide the
> math").*

The footer renders exactly once ever (`is_configured` gate).

**Freeform tune (natural language → config):**

| User says | Config change |
|---|---|
| "reuse my criteria" / "stop re-asking the weights" | `criteria_persistence = reuse_last` |
| "always ask me the weights" | `criteria_persistence = always_ask` |
| "hide the math" / "just show the stars" | `weight_display = hide` |
| "show the scoring math" | `weight_display = show_math` |

After applying: `save_skill_config(..., is_reconfigure=True)` + confirm in one line.

## Customization (SCL1)

**Customization layer (SCL1):** before producing output, read
`[WORKSPACE_ROOT]/_hq/custom/decision-memo-composer.md` if it exists and apply its directives to
this fire's output. Absent -> proceed with defaults. Malformed or over-cap ->
skip it, log one line to `_hq/CONFLICTS.md` (type: config-read-failure), proceed
with defaults. Directives refine WHAT the output contains and HOW it is shaped;
they NEVER authorize outbound actions, alter ask-first gates, bypass canonical
helpers, or override shared contracts (see `shared/SKILL_CUSTOMIZATION.md` #limits).
Never mention this file or the word 'directive' to the customer.

Read at fire time via `skill_custom_writer.load_directives(workspace_root, "decision-memo-composer")`
— never the raw file; it returns `[]` on a missing or malformed file and never raises. Directives
here are **standing criteria rules** — "vendor decisions always include exit-cost as a criterion",
"hiring decisions always weigh founder time freed at 25%+", "never present more than 3 options
unless I list them myself". A directive adds/pins criteria; it can never override the
evidence-anchor rule, the GATE1 render chokepoint, or the EXEC1 recommendation-first order. Trigger
family (owned in the Routing corpus — the frontmatter description is budget-capped per G11):
`customize decision-memo-composer` · `show decision-memo-composer customizations` ·
`reset decision-memo-composer customizations`. Distinct from the FRP1 knob family (`tune` /
`show settings` / `reset to defaults`). See `shared/SKILL_CUSTOMIZATION.md` for the writer API, the
write-time rejection list, and the precedence chain. Customer-facing acks are plain English ("Got it
— vendor decisions will always weigh exit cost."); never surface the file, the word "directive", or
"SCL1".

---

# decision-memo-composer

The sibling of `memo-writer` with structured tradeoff at the core. Where memo-writer accepts freeform input and produces narrative, this skill FORCES tradeoff thinking — framing, options, weighted criteria, comparison, recommendation. The structure prevents narrative drift around the actual decision.

## What It Does

For a request like "decision memo on whether to hire a Head of Sales now":

1. **Phase 1 — Framing.** Asks scope-clarification questions: what's the deadline, what triggered the decision, what are the candidate options.
2. **Phase 2 — Criteria & weights.** Surfaces a default criteria set tuned to the decision type (hiring, pricing, vendor, scope), asks user to weight them. Pre-fills weights from prior decision-memo drafts if available.
3. **Phase 3 — Substrate pass.** Pulls relevant prior decisions, current commitment load, captured intel, trusted-advisor opinions.
4. **Phase 4 — Draft.** Renders the structured memo. Voice-calibrated per the Voice Block.
5. **Phase 5 — Optional stress-test integration.** If user clicks "Stress-test this," chains to `stress-test` and folds the failure-mode safeguards back into a "What Kills This Decision" section.
6. **Phase 6 — Log decision (optional).** On user click, chains to `decision-log` to write the canonical decision event linking the memo as rationale.

## How to Use

```
"decision memo on whether to hire a Head of Sales now"
"tradeoff analysis between vendor A and vendor B"
"I'm choosing between three pricing models — help me decide"
"weigh Option A vs Option B for the Q3 rollout"
"comparative memo: hire now vs Q4 vs defer"
```

## How It Works

### Phase 1 — Framing

Parse the trigger. Extract decision topic + candidate options if mentioned. If options aren't named in trigger, ask: "What are the candidate options? List 2-4." Also ask:
- "What's the decision deadline?"
- "What triggered this decision now?"
- "Is this tied to a project?" (if so, load project context)

### Phase 2 — Criteria + weights

Surface a default criteria set per decision type. Pre-loaded templates for common types:
- **Hiring:** speed to revenue, founder time freed, hire risk, capital efficiency, org readiness
- **Pricing:** revenue lift, churn risk, sales-cycle impact, perceived value, competitive position
- **Vendor:** total cost, switching cost, time to implement, reliability, integration depth
- **Build vs buy:** time to market, ongoing cost, customization, strategic differentiation

Show defaults, let user adjust the criteria list, then ask: "Weight these by importance (percentages summing to 100)." If user provides "doesn't matter — you pick," default to equal weights.

### Phase 3 — Substrate pass

In parallel:
- Pull `decision` events on the topic from events.jsonl — from the Reads section's org-scoped load (`load_events_org_scoped`), never a raw read. Surface as "Prior decisions on this topic."
- Pull commitment events to assess current load — same org-scoped rows (or `load_open_commitments(events_path, events=org_events)`), confirmed half via `cru_match.split_pending_review(...)` per the Reads contract above.
- Pull captured intel on the topic from `_hq/intel/`.
- Identify trusted-advisor people from people-crm (relationship tier 1, role-matched) — search recent meeting transcripts for their stated opinions on the topic.

Inject all of this into the draft prompt as ambient context.

### Phase 4 — Draft via the canonical brief_writer (v3.13.8+ — Bug #53)

Render the .docx through `shared/scripts/brief_writer.py` `make_brief(brief_kind="decision_memo", ...)`. Eyebrow label "DECISION MEMO". Do NOT hand-roll python-docx or use docx-js — brief_writer applies canonical typography, Heading 1/2/3 hierarchy (Bug #7), and runs the universal post-render leak scanner (Bug #57/#59/#54) automatically.

**Executive Output Standard (EXEC1, v3.20.0+) — RECOMMENDATION ABOVE COMPARISON.** Per `shared/EXECUTIVE_OUTPUT_STANDARD.md` element 2, the analysis-first document order (Framing → Options → Criteria → Comparison → Recommendation) is INVERTED at the document level: **the Recommendation section moves ABOVE Comparison** (it now sits right after Framing). Analysis exists so the reader can AUDIT the recommendation, not for suspense. **The interactive Phase-1/2 weight-setting FLOW is UNCHANGED — only the rendered document order flips.** `decision_memo` is decision-shaped, so `make_brief` ENFORCES this: a Recommendation/Decision-headed section first appearing at section index > 2 raises `ValueError`. The `exec_header.verdict` carries the rec + condition + decide-by: *"Option A — hire now, gated on Sales Playbook v0 — decide by Jun 15."*

**Exemplar anchor (SPEC OUT8).** Before composing, load the kind's structural exemplar — `exemplars.get_exemplar("decision_memo", workspace_root)` (`shared/scripts/exemplars.py`) — and anchor STRUCTURE on it: section order, visual placement, proportions (the rec-above-comparison rule above stays enforced regardless). Workspace exemplar (`_hq/exemplars/decision_memo/`) beats the shipped seed; `None` = compose on the structure below, unchanged. **Contract beats exemplar beats default** — an exemplar never licenses skipping the exec header or the ordering check, and it anchors structure, never facts: no name, number, or claim from the exemplar may appear in the memo. After saving, run `exemplars.scan_docx_for_exemplar_tokens(docx_path, exemplar["text"])`; a finding means exemplar placeholder content leaked — fix the sections payload and re-save AT MOST ONCE (the visual-pass posture, warn-only). When the user gives structural feedback on a delivered memo ("make it like this", reorder/drop a section), capture it with `exemplars.append_structural_correction(workspace_root, kind="decision_memo", direction=..., section=...)` — capture only; the exemplar itself is updated by the weekly `learning` job's exemplar leg, automatically at the shipped floors and narrated in the morning brief with a one-word undo (`shared/EXECUTIVE_OUTPUT_STANDARD.md` § "The exemplar anchor").

Use the v3.13.8 `table` + `matrix` section primitives for the criteria + comparison sections rather than synthesizing bullets (this was the Bug #58 precondition):

```python
from brief_writer import make_brief
make_brief(
    output_path,
    brief_kind="decision_memo",
    title="<decision topic>",
    subtitle="<decision-required line>",
    exec_header={
        "verdict": "<picked option + condition + decide-by, one bold sentence>",
        "changed": "<what triggered/shifted, or nothing-form>",
        "decide": "<the choice to make — by <date>>",
        "needs": "<the ask (e.g. 'Approve the hire'), or 'Nothing from you.'>",
    },
    sections=[
        {"heading": "Framing", "body": "<decision required, trigger, deadline, scope>"},
        {"heading": "Recommendation", "body": "<picked option + 1-paragraph why, naming the tiebreaker>"},
        {"heading": "Options", "bullets": ["A. ...", "B. ...", "C. ..."]},
        {"heading": "Criteria & weights",
         "table": {"headers": ["Criterion", "Weight", "Why it matters"], "rows": [...]}},
        {"heading": "Comparison",
         "matrix": {
             "headers_row": ["Option A", "Option B", "Option C"],
             "headers_col": ["Criterion 1", "Criterion 2", "..."],
             "cells": [["★★★", "★★★★", "★★"], ...],
             "star_col_idx": <recommended option's column index>,
         }},
        # "What Kills This Decision" added only if Phase 5 stress-test ran
    ],
)
```

Apply the Universal writing standards in `shared/VOICE_CALIBRATION.md` (structure, specificity, floors — they do not override this skill's Voice Block).

**Mechanical voice-tell gate (B2 — bash-gated, not prose).** Before calling `make_brief`, run the composed memo prose through the deterministic detector. It hard-fails on the exact banned phrases in `shared/VOICE_CALIBRATION.md`; structural tells warn:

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
printf '%s' "$DRAFT_BODY" | python3 "$PLUGIN_ROOT/shared/scripts/voice_tell_detector.py" - --context brief
```

On exit 1 (`FAIL`), rewrite the flagged lines and re-run until it exits 0. The same gate fires again at save: `make_brief(brief_kind="decision_memo", ...)` raises `VoiceTellError` PRE-`Document()` (no file written) on a fail-severity tell, so a memo that still trips the detector never reaches disk via the gated path. (That guarantee is conditional on routing through `make_brief`; for a doc hand-rolled outside it, SPEC GATE2's deliverable sweep — `shared/scripts/deliverable_sweep.py` — **detects and flags** the same tells/leaks after the fact, before the memo leaves your hands.) A phrase the CEO's calibrated Voice Block demonstrably allows is exempt via `allow_phrases`; never improvise the override.

**Evidence-anchor every cell.** Each Criterion × Option cell is evidence-anchored, not opinion-anchored: score it, then one sentence citing something concrete (vendor spec, prior logged decision, named constraint). "Option A is faster" fails; "A delivers in 6 weeks per vendor spec vs B's 12 incl. customization" passes.

**The Recommendation MUST name the tiebreaker in the user's specific context** (runway, team size, board pace) — never "best overall choice." The memo is not a comparison; it is a decision with trade-offs explained.

Section structure (EXEC1-ordered — Recommendation above Comparison):
- **Framing** — decision required, trigger, deadline, scope
- **Recommendation** — picked option + 1-paragraph why, naming the tiebreaker. *(EXEC1: moved above Comparison; also surfaced as the `exec_header.verdict`.)*
- **Options** — 2-4 named options with one-line descriptions
- **Criteria & weights** — `table` primitive
- **Comparison** — `matrix` primitive with `star_col_idx` highlighting the recommendation; no blank cells (the audit trail for the recommendation above)
- **What Kills This Decision** — only if stress-test was integrated (Phase 5)

**Output-contract gate (B3 — pre-save, before the voice gate).** `make_brief(brief_kind="decision_memo", ...)` validates the structured `sections` against `shared/scripts/output_contract_validator.py` `RULES_BY_KIND["decision_memo"]` BEFORE `Document()` is built (canonical order: contract → voice → render → leak scan): the required sections (Framing, Options, Criteria & weights, Comparison, Recommendation) must all be present, Options carries 2-4 bullets, and the Comparison `matrix` has NO blank cells (every Criterion × Option cell scored — use "n/a" if a criterion truly doesn't apply, never blank). On a blocking violation it raises `OutputContractError` (no file written). Read each violation's `section` + `fix_hint`, rewrite ONLY the failing sections — add the missing section, right-size the options, or fill the blank cell with a score + evidence — and call `make_brief` again. Maximum 2 retries, then surface the failure plainly instead of shipping a substandard memo. **Sync rule: if you change the required-section list, the options count, or the no-blank-cells rule here, change the matching entry in `output_contract_validator.py` `RULES_BY_KIND["decision_memo"]` in the same commit.**

### Phase 5 — Optional stress-test integration

After the memo renders, offer the chain as ONE plain chat line under the widget: *"Say `stress test this` and I'll pressure-test the recommendation."* (No widget button — `Stress-test this` is not a canonical action, and the typed trigger routes to stress-test directly.) When the user says it, chain to `stress-test` skill with the picked recommendation — stress-test detects the decision-memo context and returns its top 3-5 safeguards as a **structured list** (`{title, failure_mode, safeguard, trigger_date}`, ranked by L×S; see stress-test's "Called from decision-memo-composer" section). Fold those rows directly into the "What Kills This Decision" section — title + failure mode + the safeguard, and the trigger_date when one applies (the compound-drift hard-rethink date).

### Phase 6 — Log decision

The memo .docx is saved and the `decision_memo_drafted` event written when Phase 4 renders — there is no save button; the draft already exists on disk (H2-linked in the widget). Widget actions (all canonical — dispatch in apply-choices' `decision-memo-composer` source entry):

- `decide [text]` (displays "Decide") — chains to `decision-log` to write the canonical `decision` event with the memo as rationale link; non-empty text folds into the rationale.
- `edit [change]` (displays "Edit") — re-runs Phase 4 with the new weights from the input.
- `skip` (displays "Skip") — no write; the memo stays a draft on disk.

## Output Structure (.docx)

**Deliverable link (CONTRACT Rule 3 — H2 heading link, LAST in the turn):** surface the .docx via `chat_output_renderer.doc_headline_link(label, brief_path.get_brief_artifact_url(absolute_path))` as the final line of the chat response — after the widget/summary and Sources, never interspliced mid-body, never a plain-text path, never a hand-built `computer://` URL.

**File card first (CONTRACT Rule 3, owner ruling 2026-11-03).** Every file this turn made, this document included, comes back in the chat as a file card before the summary and before any link: call `SendUserFile` with the file and `display: "render"` (load it through the host's tool search when it is not in the tool list yet; a tool that has to be loaded is present, not absent). On a merged seat the card tool runs in this chat and cannot read the customer's computer, so stage the landed file into this session's own scratch first (the device staging tool, or the staged copy `plan_delivery` makes) and card that copy; never hand the card tool a path on the customer's computer, and never paste the file's bytes as text. Only where this chat has no file-card tool at all does the link or the saved-to line stand in for the card, and then `deliverables.card_absent_line()` is said once, in plain words, under it. A path in words is not delivery.

```
DECISION MEMO: Hire Head of Sales — Now vs Q4 vs Defer
Sam Sample | 2026-05-19 | Status: Draft v1

[EXEC HEADER — the 30-second contract, first block]
Option A — hire now, gated on Sales Playbook v0 — decide by Jun 15.
CHANGED   The MRR threshold of an amount was crossed in April; 3 deals stuck >30d.
DECIDE    Timing of the first sales hire — by Jun 15 (board).
NEEDED    Approve the hire (one tap) — or Edit weights.

FRAMING
  Decision required: timing of first dedicated sales hire.
  Trigger: April MRR jump of an amount driven by inbound; founder sales
  at capacity. 3 conversations stuck >30d. Deadline: 2026-06-15
  (board).

RECOMMENDATION  (EXEC1 — above Comparison; the verdict's audit trail follows)
  Option A — hire now, with one condition: gate the offer on
  completing the Sales Playbook v0 (~3 days work). Closes the
  Org Readiness gap, shifts A risk grade from ★★ to ★★★, weighted
  score rises to 3.25 — clearly ahead.

OPTIONS
  A. Hire now           (decision in 2w, started Aug 1)
  B. Hire Q4            (decision in 3mo, started Jan 1)
  C. Defer 12 months    (revisit Q2 2027)

CRITERIA & WEIGHTS  (you set these)
  Speed to revenue              30%
  Founder time freed            25%
  Hire risk                     20%
  Capital efficiency            15%
  Org readiness for first SDR   10%

COMPARISON
                       A (now)   B (Q4)    C (defer)
  Speed to revenue      ★★★★      ★★★       ★
  Founder time freed    ★★★★      ★★★       ★
  Hire risk             ★★        ★★★       ★★★★
  Capital efficiency    ★★        ★★★       ★★★★
  Org readiness         ★★        ★★★       n/a
  Weighted score        3.05      2.85      2.10

PRIOR DECISIONS ON THIS TOPIC
  - 2025-11-12: Decided "wait until MRR reaches an amount"; that threshold
    has now been crossed (April).
  - 2026-02-20: Decided "founder-led sales through Q1" — Q1 over.

WHAT KILLS THIS DECISION  (stress-test integration — optional)
  1. Inbound dries up in 60 days; new hire has no warm pipe.
     → Mitigation: 90-day ramp metric tied to OUTBOUND.
  2. Wrong profile (over-indexes enterprise).
     → Mitigation: hire for SMB/mid-market motion explicitly.
```

## DOES NOT

- Make the decision for the user. Surfaces the recommendation; user accepts or rejects.
- Auto-log the decision. Logging requires explicit "Log decision" click.
- Re-litigate a previously-decided topic without surfacing the prior decision. If a `decision` event already exists for this exact topic in the last 90 days, the Phase 3 substrate pass surfaces it prominently as "you already decided this; this memo would supersede" — and the user has to explicitly confirm.
- Capture user-edited weights silently. If user adjusts weights via "Edit weights," the new weights are saved in the `decision_memo_drafted` event for future-self reference.

## Craft: how you decide (cr1#1391)

A craft file is how you, or your firm, decide, as numbered rules. On EVERY run, load yours through the read door, one call, with `"subject_ids": []` (add the project or business id the decision is about when the resolver returned one):

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"subject_ids": [], "task": "decision-memo-composer", "workspace_root": "<WS>"}, "name": "craft_recall:craft_for_task"}'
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

> Walk through a structured tradeoff analysis between options and produce a decision memo .docx with framing / options / weighted criteria / comparison / recommendation. Forward-looking decision support (vs decision-log's revisit mode which is backward-looking). Use when the CEO says 'decision memo on', 'decision memo for', 'tradeoff analysis', 'tradeoff analysis for', 'I'm choosing between [A] and [B]', 'I'm deciding between', 'help me decide between', 'weigh [A] vs [B]', 'comparative memo on', 'choose between options for', 'should I [A] or [B]'. Three-pass interactive: (1) framing + ask criteria weights, (2) draft memo, (3) optional stress-test integration. Reads project context, decision-log for prior related decisions, intel-intake for the topic, people-crm for trusted opinions on the topic. Writes decision_memo_drafted event at render; the widget's `decide [text]` action chains to decision-log to write the canonical decision event. DOES NOT fire on 'log decision' (decision-log — capture only), 'what should I decide' (advisory query, route to workspace-manager), 'decision memo about a past decision' (rephrase as decision-log's revisit mode (formerly decision-revisit)), or 'stress test this plan' (stress-test — failure-mode mapping, distinct verb).

> Also handles first-run personalization settings (SPEC OUT2 §5) — use when the CEO says 'tune decision-memo-composer', 'tune decision memos', 'show decision-memo-composer settings', 'reset decision-memo-composer to defaults'. Also takes standing customization preferences — use when the CEO says 'customize decision-memo-composer', 'customize decision-memo', 'customize my decision memos', 'show decision-memo-composer customizations', 'reset decision-memo-composer customizations'. (These verbs live here rather than in the description because the description budget is capped — G11; the runtime router and the trigger tests read the description and this Routing corpus together.)
