# Entity-resolve + canonical-helper enforcement (v3.13.8+)

This document is the single source of truth for the cross-skill contract
that any skill resolving people / orgs / projects from loose input MUST
follow. It also covers the canonical-helper enforcement contract for
event-substrate reads (commitments, events.jsonl).

The recurring v3.13.x bug pattern this exists to close:

> Implementation exists in `shared/scripts/`. SKILL.md references it. The
> runtime path silently substitutes an inferior freelance read or grep.

Bugs #11 / #23 / #45 / #52 are all instances of this pattern. The fix
landed in v3.13.7 for 3 skills (workspace-manager, people-crm,
transcript-search) and is generalized to all entity-resolving skills in
v3.13.8.

## Entity resolution (mandatory before substring grep)

Before resolving any person / org / project from loose input, every skill
MUST call:

```python
from entity_resolve import resolve_all
candidates = resolve_all(workspace_root, query)
```

### The resolution ladder — decision table

| Situation | You MUST | Returns |
|---|---|---|
| Any loose name (person/org/project) in input | `resolve_all(workspace_root, query)` FIRST | list[ResolveResult], confidence-sorted |
| Need the single best match | `resolve(workspace_root, query)` | top result or None |
| `go [name]` → want the linked project | `resolve_to_linked_project(workspace_root, query)` | linked project or None |
| ≥2 candidates above the top tier | disambiguation widget — NEVER silent-first-pick | — |
| `resolve_all` returns [] | substring grep allowed, MUST flag the fallback to the user | — |
| Phonetic-only match (conf 0.75) | confirm "Did you mean [match]?" then load | — |

Signature order is `(workspace_root, query)` — `query` is the SECOND argument. This is the ONLY place the ladder is explained; skills cite this doc and never restate the tiers.

### Canonical invocation example (bash + python — standard pattern)

This is the canonical resolver-invocation block. Skills cite this section rather than restating it.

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
from entity_resolve import resolve, resolve_to_linked_project
# For 'go [name]' flows that want to load a project:
result = resolve_to_linked_project('$WORKSPACE', 'Arya')
# For pure name-mention flows that want the matched entity (person/org/project):
# result = resolve('$WORKSPACE', 'Arya')
if result:
    print(f'{result.entity_type} {result.entity_id} ({result.display_name})')
    print(f'  via: {result.matched_via} (conf {result.confidence:.2f})')
    print(f'  reason: {result.reason}')
else:
    print('no match')
"
```

`resolve_all()` runs a 3-tier resolver:

- **Tier 1 — exact alias hit.** Instant, deterministic. If a query matches a
  known alias exactly, return that record. No fuzzy follow-up needed.
- **Tier 2 — fuzzy match (≥ 0.85 confidence).** Handles typos, minor
  reorderings ("Sample Sam" vs "Sam Sample"), abbreviation patterns
  (`SS` for `Sam Sample`).
- **Tier 3 — phonetic / Soundex (0.75 confidence).** Catches "Smyth"
  vs "Smith" / cross-locale spelling variants.

If `resolve_all()` returns NO candidates, ONLY THEN may a skill fall back
to substring grep against entities.json — and that fallback MUST be flagged
to the user, not silently surfaced as a single result.

**Opt-in proposal tier (WG1-B D-B5).** `resolve_all(..., include_open_proposals=True)`
adds a FINAL tier that fires only on a total miss: the query is exact-name-matched
against the open `person_proposal` queue. A hit returns
`entity_type="open_proposal"` (confidence 1.0, `record` = the proposal row with
name/evidence/captured_ts/seq). Mention-handling consumers (people-crm Gate 1,
workspace-manager's resolver gate) pass the flag and surface the pending proposal
— *"[Name] has a pending add-person proposal from [date] — '[evidence]'. Add them
/ not relevant?"* — instead of a cold "who is X"; adjudication stays with the
existing confirm-flow verbs. The default (`False`) path is byte-identical and
never reads the events log. A mention corroborates a proposal; it NEVER
auto-confirms one.

**Skipping `resolve_all()` and grep'ing directly is a contract violation
as of v3.13.8.** It produces the false-uniqueness pattern that lost the
multi-candidate disambiguation step in 5+ skills pre-v3.13.7.

## Multi-candidate disambiguation

When `resolve_all()` returns multiple candidates above its top tier's
threshold, the skill MUST surface a disambiguation widget (per the
`shared/scripts/render_path_router.py` ladder + `find_existing_person`'s
`MultipleCandidatesError` contract) rather than picking the first one.

Pre-v3.13.7 the silent-first-pick pattern lost real distinctions across
multiple skills. The v3.13.7 enforcement-gate work added MUST-language
gates to 3 skills; v3.13.8 generalizes the rule.

## Display names — render from the resolved record, never the raw spelling (v4.6.1 S3 / F-50 P2b)

Once a person (or org) resolves, EVERY rendered occurrence of their name —
widget rows, brief prose, meeting/event titles, chase drafts, email
greetings, SESSION_NOTES headers — uses the resolved record's spelling:
`entity_resolve.ResolveResult.display_name` (a person's `canonical_name`),
or equivalently `people_writer.get_person_display_names(record)[0]` /
`org_writer.get_org_display_names(record)[0]`.

Raw spellings — ASR/transcript text, Granola speaker tags, email
display-names, free-text `counterparty_name` — are MATCHING input and
EVIDENCE only. They survive in exactly two places:

1. **Verbatim evidence quotes** (a transcript excerpt quoted as evidence
   keeps its original text — never rewrite a quote).
2. **Genuinely unresolved names** — no record exists yet: `owner_external`
   rows, free-text `counterparty_name` with no `counterparty_id`, and the
   as-heard `name` inside a `person_proposal` (the proposal exists to ASK
   about that spelling). The moment a record resolves — including via a
   later `Same as` alias — rendering switches to the record's name.

The dogfood failure this closes (F-50 P2b): person resolution correctly
matched person_093 = Mira Sample, yet the widget and the meeting event
title rendered the transcript's "Myra Samples" — right record, wrong
spelling, on a customer surface. ID-resolution rules ("no `person_NNN` in
output") already existed everywhere; this rule covers the OTHER half:
the string substituted for the ID must be the record's canonical name.

## Canonical-helper enforcement (events.jsonl + commitments)

For ANY surface that displays / counts / acts on open commitments, every
skill MUST call the canonical reader:

```python
from cru_match import load_open_commitments
open_evs = load_open_commitments(events_jsonl_path)
```

The pre-v3.13.8 freelance fallback pattern (manual closure-suppression
scan with `try/except` + `isinstance(dict)` filter inline in the skill)
**is DEPRECATED.** It produces silent data divergence when:

1. malformed lines exist (Sub-bug #14b — freelance scan crashes; canonical
   `load_open_commitments` per v3.13.8 returns the surviving events + a
   non-empty `skipped` list)
2. closure-suppression rules evolve (v3.11.4 added `data.target_id` as a
   defensive closer-id field; freelance scans missed it)
3. dual-shape event schemas (HIGH/MEDIUM/LOW string vs 0.0-1.0 float
   confidence)

If `load_open_commitments()` returns degraded data (via
`load_events_defensively()`'s `skipped` channel), the skill MUST surface
the gap to the user as a soft banner ("Your activity log has N incomplete
entries — recovery pending in next update."). Do NOT silently re-implement
the read with your own filter.

The substrate-hygiene defense layer in `cru_match.load_events_defensively`
already handles malformed lines correctly and surfaces skipped-count to
consumers. Trust the canonical helper; surface its skipped-line warnings
to the customer; do not freelance.

## Seq reservation (events.jsonl writers)

Every event writer MUST call the canonical helper:

```python
from next_seq import next_seq
seq = next_seq(events_jsonl_path)
```

Do NOT compute `tail+1` (tail line may have no seq) or `max(seqs)+1` (would
propagate nano-epoch artifacts). The helper handles both shapes correctly.

## Skills covered by this contract (v3.13.8 audit)

The following skills MUST contain a reference to this document at the top
of their SKILL.md OR the inline ENTITY_RESOLVE_PROTOCOL preamble. The
cleanup / pre-ship enforcement test
(`tests/run_entity_resolve_enforcement_test.py`) fails if a new skill that
does loose-input resolution lands without one of these markers.

- workspace-manager
- people-crm
- transcript-search
- dormant-customer-scan's threads lens (formerly thread-resurrection, folded in SKILLMERGE1 2026-09-03)
- intro-broker
- follow-up-ritual
- calendar-writer
- email-writer
- dormant-customer-scan
- morning-briefing

Skills that only act on already-resolved IDs (apply-choices,
meeting-notes Step 9b, scheduled-task orchestrators after their
classifier phase) are exempt — they receive resolved IDs from the
caller and do not perform loose-input resolution themselves.

## Why this matters

A SKILL.md instruction is a soft hint to the runtime. A shared protocol
document plus a structural test is a hard floor. The v3.13.7 ship
established the pattern for 3 skills; v3.13.8 extends it to all 10.
