---
name: commitment-backlog-sweep
surfaces: both
description: "One pass over the OPEN commitment backlog, over mail history the daily passes skip. Fires on: 'clean up my commitments', 'sweep my backlog', 'backlog sweep', 'commitment amnesty', 'review amnesty', 'expire the review pile', 'review amnesty including what I un-did', 'drop everything from that meeting' (not the write-up), 'drop everything that ingest captured', 'drop everything that import captured', 'commitment backlog', 'walk me through my backlog'. Closes what delivery evidence settles; asks about the rest in ONE digest. Add `show me first` to preview. Both drains also run on their own, silently. DOES NOT fire on 'process the meeting' / 'meeting notes' (meeting-notes), 'triage my commitments' / 'review my open commitments' / 'burn down my commitments' (commitment-triage — no mail history), 'clean up my workspace' / 'tidy up' / 'weekly cleanup' (cleanup), 'show my list' (show-my-reminders), 'reconcile my sent mail' (reconcile-sent), or 'scan for commitments'."
---

# commitment-backlog-sweep

The mail matchers are **forward-only**. Both reconcile cursors only move ahead, so
evidence sitting in old mail is never re-read, and nothing in an update is
retroactive. Meanwhile the open list grows for months. This skill is the one pass
that looks backwards.

It sorts the backlog into four honest piles:

1. **already settled by evidence in your mail** — closed on the spot, each with
   the evidence line and the batch id so `undo` is one word;
2. **looks handled** — evidence short of the bar, so it asks;
3. **the same thing written twice** — grouped side by side, never merged for you;
4. **gone quiet** — no evidence and no movement for months: still real?

**The four-pile pass above runs on demand only.** It is not a scheduled task, it
registers nothing, and it does not touch the schedule set-up. It runs because
somebody asked.

**The two DRAINS are the exceptions, and neither of them is that pass.** Since
REVSCHED1 the review-tier drain runs silently as a job inside the
`maintenance` task the workspace already has — daily since UNCONFEXP1 (M's
2026-08-30 ruling: an unconfirmed extraction nags for its short window, then
closes out on its own; Review amnesty, section E); since
SWEEPSCHED1 the confirmed-tier drain runs the same way, weekly (Amnesty, section D).
Both still add no scheduled task of this skill's own and both still register
nothing: each rides that existing taskId. Nothing else above this line ever
fires on a schedule.

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

## Skill Boundary

- **Use commitment-backlog-sweep for:** the backwards-looking pass that reads
  historical mail for evidence, and the two judgment piles (duplicates, gone
  quiet) that nothing else surfaces.
- **Use `commitment-triage` for:** "triage my commitments" / "review my open
  commitments" / "burn down my commitments" — the full-set housekeeping widget
  sorted by age. It reads no mail history and closes nothing on evidence; it is
  the surface for working the list, this is the surface for shrinking it.
- **Use `cleanup` for:** "clean up my workspace" / "tidy up" / "weekly cleanup" —
  workspace maintenance. Nothing to do with commitments.
- **"show my list" is retired** (cr1#552): show-my-reminders answers it in one line.
- **Use `reconcile-sent` for:** "reconcile my sent mail" / "catch up my sent
  mail" — the daily forward pass over new mail since the cursor.

## Writer Contract

Read `shared/WORKSPACE_API.md` first. Every write goes through a locked, gated
helper — never a hand-rolled append:

- the scan's own audit event, and the automatic closes it applies — via
  `commitment_backlog_sweep.scan`, which appends the `backlog_sweep` event
  through `atomic_append_jsonl` and closes through
  `commitment_state.close_commitments` (THE single closure path);
- everything the user confirms afterwards — via
  `commitment_backlog_sweep.apply_decisions`, which closes through
  `close_commitments` and merges through `commitment_state.supersede_commitment`;
- the two bulk verbs — via `commitment_backlog_sweep.apply_amnesty` (which
  re-derives its own pile through `amnesty_plan` and hands it to
  `apply_decisions`) and `commitment_backlog_sweep.accept_handled_decisions`
  (which composes rows for `apply_decisions` and writes nothing itself). Neither
  adds a writer, an event type, or a reverser;
- the two REVIEW-TIER bulk verbs — via
  `commitment_backlog_sweep.apply_review_expiry` and
  `commitment_backlog_sweep.apply_ingest_kill`, each re-deriving its own pile
  through `review_expiry_plan` / `ingest_kill_plan` and handing it to
  `apply_decisions`. Same story: no new writer, no new event type, no new
  reverser. These two are the only verbs in this skill that reach the
  UNCONFIRMED pile, and they never reach anything else.

Reads: the mail connector (historical window only), `events.jsonl`,
`entities.json`, `_hq/data/skill_config/commitment-backlog-sweep.json`.

**The reconcile cursors are never read-for-advance and never written.** This sweep
owns its own window and must leave the daily passes' catch-up state exactly where
it was — advancing it would strand every message in between forever.

## The job (do exactly this)

**Before any python snippet (Rule 22):** resolve the plugin root and run every
snippet from it — the cwd never persists and `shared/scripts` only resolves from
the plugin root:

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

### On a merged seat: every step through the door (SWEEPDOOR1, cr1#938)

When the preamble resolved a merged seat (the folder is on the computer, this
chat is not), the python blocks below are NOT run here: each step is ONE door
call, rendered with `workspace_access.py plan` and pasted verbatim, exactly as
the preamble says. The mail is read here, with this chat's own connector,
exactly as Step 2 says. **Months of mail never go through a call's
arguments**: the door refuses a payload that large. Land them as ONE JSON
text with `plan write` at `_hq/.system/backlog-sweep/mail.json` (`{"sent_messages":
[...], "inbound_messages": [...]}`, or `{"fetch_blocked": "<what was
missing>"}`), and the scan reads them beside the data and removes the file.
The scan keeps its full receipt beside the data too, until the next scan
replaces it, so the digest and accept-all read it there and nothing heavy
crosses back; each names the scan's `batch_id`, and a receipt from any other
run is refused with its own line.

| Step | Door | Name | Arguments |
|---|---|---|---|
| 1 and 2's reads | `run_helper` | `commitment_backlog_sweep:door_setup` | `workspace_root: "<WS>"`, and `window_days` / `age_out_days` / `item_cap` only when the owner typed one |
| 3, the mail | `write` | (the verb) | `rel: "_hq/.system/backlog-sweep/mail.json"`, `data`: the JSON text above |
| 3, the scan | `run_writer` | `commitment_backlog_sweep:scan_staged` | `workspace_root: "<WS>"`; `user_person_id`, `window_days`, `age_out_days`, `item_cap`, `resume_after`, `provider` from `door_setup`'s answer; `dry_run: true` only for "show me first" |
| 4, the self-check | `run_helper` | `commitment_backlog_sweep:validate_sweep_ran` | `workspace_root: "<WS>"` |
| 5, the digest | `run_writer` | `commitment_backlog_sweep:render_digest` | `workspace_root: "<WS>"`, `batch_id` from the scan's answer, `page` |
| 5, the queue offer | `run_helper` | `commitment_backlog_sweep:review_offer` | `workspace_root: "<WS>"`, `user_person_id` |
| 6, the owner's choices | `run_writer` | `commitment_backlog_sweep:apply_decisions` | `workspace_root: "<WS>"`, `user_person_id`, `batch_id` from the scan's answer; `args_file` holding `{"decisions": [...]}` |
| 6, accept all | `run_writer` | `commitment_backlog_sweep:apply_accept_handled` | `workspace_root: "<WS>"`, `user_person_id`, `batch_id` from the scan's answer; `n: 0` comes back with its `line`, said as it is |
| amnesty | `run_helper` then `run_writer` | `commitment_backlog_sweep:amnesty_plan` (`older_than_days`), then `apply_amnesty` (`user_person_id`, `older_than_days`, and `batch_id` when reached from the digest) | `workspace_root: "<WS>"`, as in the Amnesty section |
| guided clean-up, steps 2 and 3 | `run_helper` | `commitment_backlog_sweep:guided_piles` | `workspace_root: "<WS>"`, `user_person_id`, `people_from` (the last answer's `people_next`) |
| guided clean-up, a pile press | `run_writer` | the pile's `apply.name` | `workspace_root: "<WS>"` plus the pile's `apply.args`, unchanged |
| guided clean-up, a person or project press, its Undo | `run_writer` | `still_yours:review_apply` | `workspace_root: "<WS>"`; `args_file` holding `{"choices": [...]}` (the `apply.choices` shown, or one `{"id": "cu-undo", "action": "undo", "undo": [...]}`) |
| review amnesty | `run_helper` then `run_writer` | `review_expiry_plan` / `ingest_kill_plan`, then `apply_review_expiry` / `apply_ingest_kill` (module `commitment_backlog_sweep`) | `workspace_root: "<WS>"`, `user_person_id`, and the section's own arguments (`older_than_days`, `source_ref`) |

The scan's answer carries `batch_id`, `summary`, `n_age_out` and
`age_out_days`: Step 5's lines and Step 6's batch read them from it.
`render_digest`'s `result.html` goes to `show_widget` verbatim, as Step 5
says; its audit page is already landed. Every rule in the steps below holds
unchanged: what each pile means, the confirms, the one-batch `undo`.

**When a step cannot run here, one sentence and stop.** An envelope with
`ok: false` (or a `result` with `ok: false`) says its own `line` when it has
one. Without one, say exactly: "The commitment clean-up could not run here, so nothing was read, closed or changed; your open commitments are on the Hub, in Work, under Commitments; Late shows the overdue ones."
Never send the owner to `triage my commitments` or to a Claude Code session on their own computer (owner ruling, cr1#938).

### Step 1 — settings, and the window

```python
import sys; sys.path.insert(0, "shared/scripts")
import commitment_backlog_sweep as sweep
from primary_user import resolve_primary_user
from skill_config_writer import load_skill_config

WORKSPACE = "<absolute path to the workspace root>"
user_id = resolve_primary_user(WORKSPACE)     # deterministic — never guess (Bug #102)

# `load_skill_config` returns the whole ENVELOPE (schema_version, configured_at,
# skill_name, config) — the values live one level down. Reading the envelope
# directly is the bug that makes a configured workspace silently fall back to
# the defaults below, with nothing going red. Unwrap it exactly as the
# verified-correct reader does (`commitment_backlog_sweep._configured_age_out_days`),
# flat-shape tolerance included.
saved = load_skill_config(WORKSPACE, "commitment-backlog-sweep") or {}
cfg = saved.get("config") if isinstance(saved.get("config"), dict) else saved

window_days  = cfg.get("window_days",  sweep.DEFAULT_WINDOW_DAYS)    # 180
age_out_days = cfg.get("age_out_days", sweep.DEFAULT_AGE_OUT_DAYS)   # 30
item_cap     = cfg.get("item_cap",     sweep.DEFAULT_ITEM_CAP)       # 60
```

The command overrides the config: "sweep my backlog, last 90 days" sets
`window_days=90`; "age out at 60 days" sets `age_out_days=60`. Say which numbers
you used, in plain words, in the answer.

A previous run that stopped at the cap left its resume point on its own receipt:

```python
prior = sweep.last_scan(WORKSPACE)            # newest audit's data, or None
resume_after = prior.get("resume_after") if (prior and prior.get("has_more")) else None
```

If `prior` exists and `has_more` is False, say so plainly ("I swept the whole
backlog on <date> — running again only picks up what has changed since") and
continue only if they want it.

### Step 2 — fetch the historical mail, and ask for the window TWO ways

Resolve the mail connector's search/list tool at runtime by tool name (the server
id is per-install — never hard-code it). Then:

```python
from connector_adapters.mail import compile_search
from connector_adapters.provenance import resolve_mail_provider

provider = resolve_mail_provider(WORKSPACE)              # the declared backend
start    = sweep.window_start(days=window_days)          # ISO instant
sent_query    = compile_search(sweep.window_intent(start, direction="sent"), provider)
inbound_query = compile_search(sweep.window_intent(start, direction="inbound"), provider)
extra_params  = sweep.structured_window_params(provider, start)   # e.g. {"start_date": ...}
```

**Pass BOTH**: the compiled query AND `extra_params` into the connector call.
Where a provider exposes a real structured date parameter, that is the one that
enforces; where it does not, the compiled form asks in the provider's own terms.
Neither is trusted — Step 3 re-checks every returned message against the window
itself. On this substrate a floor asked for in words has been ignored by hours and
by months, repeatedly, so it is checked rather than assumed.

Build the two lists exactly as the daily passes do:

- `sent_messages`: `{message_id, ts, thread_id, has_attachment,
  attachment_names, recipient_person_ids, recipient_names, subject, body}`
- `inbound_messages`: `{message_id, ts, sender_person_id, subject, body,
  thread_id, has_attachment}`

**`ts` must be the connector's own raw ISO-8601 timestamp, never a display date.**
It is the one field where being absent is not safe here: across months of mail
MOST messages predate MOST open items, and the ordering check that refuses those
is fed by `ts`. A message with no usable date is DROPPED by the sweep and counted,
rather than scored with the check switched off. `thread_id` and `has_attachment`
are what let a message be recognized as the delivery rather than as words about
it; omitting them is safe but leaves those checks inert, and the receipt says so.
Never infer `has_attachment` from a body that says "attached".

**If the mail read cannot happen at all** — no connector resolves, the budget is
exhausted, every account is unclassified — call Step 3 with empty lists AND
`fetch_blocked="<what was missing, in plain language>"`. The audit lands stamped
blocked, nothing is closed, and the self-check refuses it. Do not hand it empty
lists and let a clean zero stand for a read that never happened.

### Step 3 — the scan (ONE call)

```python
receipt = sweep.scan(
    WORKSPACE,
    user_person_id=user_id,
    sent_messages=sent_messages,
    inbound_messages=inbound_messages,
    window_days=window_days,
    age_out_days=age_out_days,
    item_cap=item_cap,
    resume_after=resume_after,
    provider=provider,
    dry_run=False,          # True for "show me first" — see below
)
```

**Default mode applies the automatic tier** — exactly the closes the daily
matchers would have made in real time, narrowed to the two evidence bases
(you delivered it; they replied in the conversation the item came from). A match
that rests only on the wording of a subject line is never applied automatically
here, however high it scores: over months of mail a subject that names the thing
is the common case, not the rare one. Those land in the "looks handled" pile.

**"show me first" / "preview" / "dry run" sets `dry_run=True`**, and then the run
writes NOTHING except its own audit row — no closes, no archives, no proposals.

An unresolved primary user raises `PrimaryUserUnresolvedError`: nothing is read,
nothing is written, no audit row exists. Do NOT catch it and continue — with no
user, every check is inert and a clean zero would be a lie about an empty backlog.

### Step 4 — self-validate (mandatory)

```python
v = sweep.validate_sweep_ran(WORKSPACE)
# v["ok"] must be True. False -> do not report success; say what happened.
```

### Step 5 — ONE digest, through the canonical transport

```python
from widget_transport import render_and_persist
# CLUSTER1 — pass the workspace so the "Looks handled" and "Gone quiet"
# lists render one line per real-world item (survivor + "+N folded" +
# read-only expand + the `keep as one` tap, ids widget-embedded). The merge
# and auto-closed sections are untouched, and with nothing clustering the
# view is byte-identical.
view = sweep.digest_view(receipt, page=1, workspace_root=WORKSPACE)
transport = render_and_persist(
    data_view=view, wrapper="fragment",
    persist_dir="<WORKSPACE>/_hq/.system/widgets", page=1)
```

**Load the widget tool before anything else** (`shared/CHAT_ACTION_WIDGET.md` § Finding the widget tool first): on the merged and half-merged seats it is deferred, and a listed deferred tool counts as present; ToolSearch loads it, its setup tool runs first, then the relay.

Relay `transport["html"]` verbatim as `mcp__visualize__show_widget`'s
`widget_code`. Never hand-write the widget HTML and never write it anywhere else —
the rendered digest already carries the coverage block (what was read, what could
not be reached and why, how many items are anchored to an email conversation at
all, how big the meeting-sourced pile is), and it reads it out of the view under
the key the widget mode it chose actually renders. Do not re-narrate those numbers
above the widget; the widget says them.

Then STOP. Widget, then a short plain-English line if anything needs saying —
`receipt["summary"]` is written for that and can be pasted verbatim. No event-type
names, no field names, no counts you typed yourself.

**One extra line, and only when the quiet pile is big.** When
`receipt["n_age_out"] >= sweep.AMNESTY_OFFER_AT` (10), add exactly one line under
the widget offering the bulk clear: say `commitment amnesty` and the whole quiet
pile goes in one confirm. Below that count the pile is workable row by row and the
offer is noise. Never volunteer it for the other three piles — the duplicate and
looks-handled piles are judgment, not volume.

**And one for the OTHER pile, on the same rule (REVSCHED1 §3-1).** The four piles
above are the CONFIRMED backlog. The unconfirmed pile — the guesses nobody has
answered — is a separate tier with its own bulk verb, and it was reachable only by
a user who remembered the phrase. Ask for its offer line:

```python
offer = sweep.review_offer(WORKSPACE, user_person_id=user_id)   # None below the bar
```

When it returns a dict, paste `offer["line"]` verbatim as a second line under the
widget. `sweep.REVIEW_OFFER_AT` (10) is the bar and `review_offer` applies it — do
not compare a count yourself, and do not compose the sentence: the queue header
prints the same line from the same function so the two surfaces cannot offer two
different things. It is a PURE READ that never refuses; `None` means "no offer",
including on a workspace whose primary user cannot be resolved, and it is silence
rather than an error line under a list the user came to read.

### Step 6 — Apply (only when the user acts)

The digest's Apply button sends the standard `apply choices: [...]` message, which
`apply-choices` dispatches back here (`src: "backlog-sweep"`). Nothing in the
three manual piles is written before that.

```python
out = sweep.apply_decisions(
    WORKSPACE, decisions,             # rows carry commitment_id + bucket + action
    user_person_id=user_id,
    batch_id=receipt["batch_id"],     # the SAME batch, so one `undo` covers the run
)
```

Verbs, and only these: `mark done` on a "looks handled" row (closes, resolution
`done`, the row's own evidence attached); `drop` on a "gone quiet" row (closes,
resolution `dropped`, marked as an age-out so it is distinguishable from a
deliberate drop — nothing is deleted and `undo` reopens it); `merge` on a
duplicate group (folds into the OLDEST item, keeping both sources, the absorbed
item closing as a duplicate). `still valid` / `keep both` / `skip` write nothing
at all — a decision to leave something alone is not an event.

**The in-context bulk verbs.** While the digest is on the table two of the piles
can be answered wholesale instead of row by row. Both need an explicit yes, both
ride the digest's OWN `batch_id`, so one `undo` still covers the entire run.

`mark them all done` / `accept all` — the "looks handled" pile:

```python
rows = sweep.accept_handled_decisions(receipt)   # [] when that pile is empty
out  = sweep.apply_decisions(WORKSPACE, rows, user_person_id=user_id,
                             batch_id=receipt["batch_id"])
```

It composes ONLY the proposed rows, each closing on its own evidence line. An
empty list means there was nothing to accept — say so; never apply `[]` and
report a successful run of zero. This verb lives only while the receipt is in
hand: the mail evidence behind those rows is stored nowhere (on a merged seat,
only beside the data until the next scan replaces it), so a later turn has
to run the sweep again to get it back. Rows that were already settled elsewhere
come back as no-ops and are acknowledged honestly, not re-closed.

`drop all the quiet ones` — the gone-quiet pile, at the bar this digest used:

```python
plan = sweep.amnesty_plan(WORKSPACE, older_than_days=receipt["age_out_days"])
# show plan["confirm"], get an explicit yes, THEN:
out  = sweep.apply_amnesty(WORKSPACE, user_person_id=user_id,
                           older_than_days=receipt["age_out_days"],
                           batch_id=receipt["batch_id"])
```

A bulk drop gets the same confirm sentence whether it is reached from the digest
or from the phrase — see the Amnesty section below for what that sentence has to
carry and why it is never paraphrased.

## Guided clean-up — one pass through a big backlog (cr1#2208)

**`clean up my commitments` and `walk me through my backlog` come here.** A new
client's first backlog can hold hundreds of items, and the one-digest pass stops
at 60. This walks the owner through it in three steps, one round at a time, in
the same chat, until the backlog is done or the owner says stop. It runs in a
chat with the owner (a consultant runs it in session one). It never runs on a
schedule, and nothing in it carries on unattended.

**No new way to close anything.** Every press goes through a writer this skill
or the Still yours? review already has: the scan (Step 3), `apply_accept_handled`,
`apply_amnesty`, `apply_review_expiry`, `apply_ingest_kill`, and
`still_yours.review_apply`. The fence those writers hold (personal items,
people put off limits) holds here unchanged.

**The words of every round.** Each round ends with one short line that says in
plain words what was closed and how to undo it, then what comes next. No batch
ids, file names, tool names, page counts or code words. For example: "Closed 7
that your email shows are done. Say "undo" to open them again. Next: the next
60 items. Go on, or stop?"

**"stop" ends it at once.** When the owner says stop, end, enough, later, or
anything that is not a yes to the next round, run nothing more, write nothing
more, and say in one line where it stopped ("Stopped after step 2. Say "clean up
my commitments" to pick up from here."). A round never starts without the
owner's go in this chat.

### Step 1 — close what the mail settles

Run Steps 1 to 4 above exactly as written (the window, the mail read, the scan,
the self-check), with the scan's own 60-item batch. Then, instead of the digest:

- Say what the mail closed: "Closed N that your email shows are done. Say
  "undo" to open them again." (the scan's `n_closed`; when nothing closed, say
  so).
- If the "looks handled" pile has items, list up to 8 titles and ask: "N more
  look done, but the email is not sure. Close them as done too?" On a yes, run
  accept all (Step 6's `apply_accept_handled`) and say "Closed N as done. Say
  "undo" to open them again."
- **Past the 60-item stop.** When the scan answers `has_more`, ask "Next: the
  next 60 items. Go on, or stop?" On a go, run the scan again: `door_setup`
  (or `last_scan`) already carries the resume point, and on a merged seat the
  same mail is written to the staging file again first. Repeat, one round per
  go, until `has_more` is false. Then say "Your email is checked." and offer
  step 2.

Duplicates and the gone-quiet list from the digest are not shown here; the
quiet items come back as a pile in step 2, and the rest in step 3.

### Step 2 — big piles, each with a preview and one Undo

Call `guided_piles` (read only). Its `piles` are, in order: quiet for the
workspace's age-out days or more (`age`), never confirmed (`unconfirmed`), one
import that left five or more unconfirmed items (`import`), and each archived
project with open items (`project`). Show the piles as a short list (label and
`n_total`). Then take them one at a time, the owner's pick first:

1. Show the pile's `preview` titles (up to 8) and its `ask` sentence VERBATIM.
   The sentence carries the count, what happens, that nothing is deleted, how to
   undo it, and, over 100, that this press takes the oldest 100 and how many
   stay.
2. Wait for an explicit yes. Anything else is a no for that pile.
3. On the yes, run the pile's `apply` exactly as given (`apply.name` with
   `apply.args`, or `still_yours:review_apply` with `apply.choices`). A press
   reaches at most 100 items.
4. Say what happened in one plain line: "Dropped N. Say "undo" to open them
   all again." Use the writer's own count (`n_applied`, or the applied
   results); when it is short of what was asked, say how many and that the
   rest were left as they were.
5. Undo: for `age`, `unconfirmed` and `import`, "undo" is the ordinary undo of
   that press's batch. For a `project` press, keep the `undo` list its result
   answered and on "undo" send it back as one `{"action": "undo", "undo":
   [...]}` choice; say the review's own line.
6. A pile with `n_left` above 0 is offered again for its next 100. A pile with
   no `apply` (an archived project over 100 items) is said in its own words and
   skipped.

Call `guided_piles` again after every press: the piles are always read fresh.

### Step 3 — "Still yours?" person by person

From the same `guided_piles` answer, `people` lists up to 12 people with old
items on them, the most items first (`n_people` in all; `people_next` starts the
next 12). For each person, in order:

1. "Still yours? <name>: N old items." and the `preview` titles. The owner can
   answer item by item (keep, done, drop), or drop all with that person.
2. Item by item: one `still_yours:review_apply` press with one choice per item
   the owner named (`{"id": "cuN", "action": "keep" | "done" | "drop",
   "commitment_id": ...}`). Say the result in plain words: "Kept 2, marked 1
   done, dropped 3. Say "undo" to put them back."
3. **Drop all with <name>**: show the person's preview and count first, then
   their `ask` sentence VERBATIM, and wait for an explicit yes. On the yes, send
   the person's `apply.choices` (at most 100) in one press. Keep every `undo`
   token the results answered; one "undo" sends them all back as one
   `{"action": "undo", "undo": [...]}` choice. Say "Dropped N with <name>. Say
   "undo" to put them all back."
4. Then: "Next: <next name>. Go on, or stop?" After the last of the 12, call
   `guided_piles` with `people_from` = `people_next` and carry on while there is
   a next page.

Items with nobody else on them (`n_no_person`) come last, as one more round of
item-by-item choices, never a drop-all.

When nothing is left: "Your backlog is clear." and what was closed this pass,
in one line.

## Amnesty — the whole quiet pile in one confirm

**`commitment amnesty` comes straight here.** No mail read, no Steps 2–3. The
quiet pile is a question about the event log alone — no evidence to fetch, no
cursor to touch — so making somebody sit through a 180-day mail pass to answer it
is exactly why that phrase never did what it says. The sweep's other triggers
still run the full pass above.

Why this cannot be a replay of a digest: the sweep's audit event does not persist
the quiet rows, so there is nothing on disk to replay. Amnesty re-derives, every
time, and that is the right shape — an item that stopped being quiet in the
meantime simply is not in the answer.

### A — the plan (writes nothing)

```python
import sys; sys.path.insert(0, "shared/scripts")
import commitment_backlog_sweep as sweep
from primary_user import resolve_primary_user

WORKSPACE = "<absolute path to the workspace root>"
user_id = resolve_primary_user(WORKSPACE)        # deterministic — never guess
plan = sweep.amnesty_plan(WORKSPACE)             # "past 90 days" -> older_than_days=90
```

The bar resolves itself, in this order: the number in the phrase, else the
workspace's configured `age_out_days`, else **30 days**. That default moved from
45 in SWEEPSCHED1 and this phrase inherits it deliberately: the weekly job below
clears at the same bar, and a phrase that offered one number while the schedule
acted on another would be two answers to one question. `amnesty_plan` reads
`events.jsonl` and nothing else, and it writes nothing at all — no audit row, no
close, no cursor.

`plan["ok"]` is False when the bar is under 7 days. Say `plan["reason"]` and
stop: under a week is this week's work, and one confirm is the wrong shape for
it. Do not silently substitute a number they did not give.

### B — the confirm (prose, and it has to be theirs)

Show `plan["preview"]` — the pile, oldest first — then `plan["confirm"]`
VERBATIM. That one sentence already carries the count, the bar, the fact that
nothing is deleted, and the one-word undo. Do not paraphrase it, do not shorten
it, do not split it: a bulk verb is exactly as safe as the sentence the user said
yes to. When the pile is empty `plan["confirm"]` says so — say that and stop.

Wait for an explicit yes. An unanswered offer is not a yes, and neither is
"sure, clean it up" said about something else.

### C — apply, on that yes and nothing else

```python
out = sweep.apply_amnesty(WORKSPACE, user_person_id=user_id,
                          older_than_days=<the same number you showed, or None>)
```

It re-derives the pile itself and takes no row list — there is deliberately no
parameter to hand it one. Anything settled between the offer and the yes falls
out silently, which is correct: what the user confirmed was a pile, not a set of
ids.

Ack with `out["summary"]` verbatim. If `out["n_applied"]` is short of
`out["n_planned"]` the summary already says why — do not smooth that over. If
`out["ran"]` is False nothing was written at all; say `out["reason"]` instead of
reporting a run that cleared zero.

Every close lands reversibly, as an aged-out drop in ONE `swb_` batch, so a
single `undo` reopens all of them.

### D — the weekly job is gone; the clear is the customer's word

Until v5.31.0 the same clear also ran as a silent weekly job (`age-out`, SWEEPSCHED1). M retired it on 2026-09-13 (R1): the 45-day rest / 60-day let-go silence door is the only silence door, and the v5.31.0 release action disables the job on every seat. There is no `age-out` job in `maintenance_dispatcher.MAINTENANCE_JOBS`, no command line for it, and nothing for you to check or narrate about it. This skill is on demand only. `commitment amnesty` remains the customer's own act, applied in one `swb_` batch with one `undo`, never credited to a background pass.

## Review amnesty — the UNCONFIRMED pile, which is a different pile

**`review amnesty` comes straight here.** Everything above this heading is about
CONFIRMED work: things somebody agreed were real. This section is about the other
pile entirely — the unconfirmed extractions sitting in the needs-your-call queue,
which on a mature workspace is the biggest number anywhere in it.

Why they need a verb at all: an unconfirmed extraction is a GUESS. It cost
nothing to write, it is barred from auto-close and from chasing, and nothing in
the system ever retires one. So the queue only grows, and a queue nobody can
finish is a queue nobody opens. The per-row verbs on that queue are correct and
unchanged — they are simply not a plan for hundreds of rows.

**Say both halves of this, out loud, whenever you run it.** Clearing the pile
**drains the stock**. It does nothing about the **inflow** — what stops the queue
refilling is the capture side getting better at deciding which extractions to
commit and which to surface, which is separate work. A user who is told only the
first half will clear the pile once, watch it refill, and conclude the product
does not work. Two sentences now is cheaper than that.

There are two verbs, and they are not interchangeable:

| verb | the argument it makes | reaches |
|---|---|---|
| **review expiry** | time — nobody answered inside the window | every unconfirmed capture with no movement for N days |
| **ingest kill** | provenance — one import went wrong | every unconfirmed capture from ONE named meeting or import |

### A — the plan (writes nothing)

```python
import sys; sys.path.insert(0, "shared/scripts")
import commitment_backlog_sweep as sweep
from primary_user import resolve_primary_user

WORKSPACE = "<absolute path to the workspace root>"
user_id = resolve_primary_user(WORKSPACE)        # deterministic — never guess

plan = sweep.review_expiry_plan(WORKSPACE, user_person_id=user_id)
# "expire the review pile past 30 days" -> older_than_days=30
```

The bar resolves itself, in this order: the number in the phrase, else the
workspace's configured `review_expiry_days`, else **2 days**
(`UNCONFIRMED_NAG_DAYS` — UNCONFEXP1, from M's 2026-08-30 ruling: an
unconfirmed extraction "can nag for like a day or two", then it closes out).
That is a much shorter fuse than the confirmed pile's 30, deliberately: a
guess nobody answered while the conversation was still warm is a guess whose
context has gone, and waiting will not improve the answer — the old
escalate-and-nag posture measurably produced accumulation, not answers.
`review_expiry_days` is a separate config key from `age_out_days` — one
number for both piles would silently move whichever was tuned second.

`plan["ok"]` is False in two cases. Under **1 day** the bar is below the floor:
say `plan["reason"]` and stop, because anything younger is what the workspace
heard this morning and one confirm is the wrong shape for it. And when the primary
user cannot be resolved it refuses outright — "yours vs not yours" computed
against nobody is a wrong answer, not a smaller one.

For one bad import, name it instead of picking a date:

```python
plan = sweep.ingest_kill_plan(WORKSPACE, "<meeting or ingest id>",
                              user_person_id=user_id)
```

No threshold and no floor on this one: it argues from a defect rather than from a
date, so a cluster written an hour ago is exactly the case it exists for. Either
spelling of the id works (`granola:<id>` or the bare `<id>`) — use the one the
user's own surface showed them. A blank id is REFUSED rather than matched against
nothing; a confident "nothing to clear" about a pile sitting right there is the
worse answer.

### B — the confirm (prose, and it has to be theirs)

Show `plan["preview"]` — **yours first, then not yours** — and then
`plan["confirm"]` VERBATIM.

The owner split is on screen because roughly half a real queue page is other
people's promises, captured because they were said in the user's meeting. Someone
deciding whether to clear hundreds of rows needs to see which half is which
BEFORE they answer; a single total hides exactly the fact that changes the answer.
`plan["n_review_total"]` is how big the whole tier is, so you can say how many of
the whole pile this window reached instead of implying it found everything there
is.

Do not paraphrase the confirm, do not shorten it, do not split it. It already
carries the count, the split, the bar, the fact that nothing is deleted, the
one-word undo — and the one thing a user could otherwise get wrong: clearing does
NOT stop the same thing being captured again. If it comes up in a later meeting or
a later email it is fresh evidence and the workspace will capture it again,
normally. A user who thinks this means "never hear about this again" is being
asked to say yes to something the system will not do.

Wait for an explicit yes. An unanswered offer is not a yes.

### C — apply, on that yes and nothing else

```python
out = sweep.apply_review_expiry(WORKSPACE, user_person_id=user_id,
                                older_than_days=<the same number you showed, or None>)
# or, for one bad import:
out = sweep.apply_ingest_kill(WORKSPACE, user_person_id=user_id,
                              source_ref="<the id you showed>")
```

Both re-derive their own pile and take no row list — there is deliberately no
parameter to hand them one. Anything confirmed, dropped or answered between the
offer and the yes falls out silently, which is correct: what the user confirmed
was a pile, not a set of ids.

Ack with `out["summary"]` verbatim. When `out["n_applied"]` is short of
`out["n_planned"]` the summary says why **per cause**, read off what the writer
actually returned — do not smooth that over and do not substitute a tidier
reason. There are three, and only the first is a race:

- **already answered** — somebody settled the row between the offer and the yes;
- **held back** — the row owns smaller pieces that are still open, and clearing
  the top one would have closed them too, so the closure path refused. This is
  not a race and it will repeat on every run until those pieces are dealt with,
  which is why the summary says so out loud instead of calling it answered;
- **refused** — anything else. Named as a refusal with no story attached,
  because inventing one is exactly the bug this wording replaced.

When `out["ran"]` is False nothing was written at all; say `out["reason"]` rather
than reporting a run that cleared zero. When `out["ran"]` is True but
`out["n_applied"]` is 0, the summary leads with "Nothing was cleared" and offers
**no** undo — do not add one back, there is no batch to reopen.

Every close lands reversibly in ONE `swb_` batch, so a single `undo` puts the
whole batch back **in the queue** — as unconfirmed captures, exactly the state
they left. Note that the undo is itself movement, so the same expiry phrase will
not immediately re-lapse what the user just put back; that is the point of undo.

### D — the door: `review amnesty including what I un-did`

That shield has a measured cost. An exploratory apply → undo resets the quiet
clock on every reopened row, so the same phrase cannot reach them again for a
whole re-accrual window. On 2026-08-19 one operator `undo` of a 106-row batch
held all 106 out of the bulk verb for a fresh 14 days, and the next run could
reach 21 of the 86 rows that were over the bar. Try-before-you-buy was not a flow
the design permitted.

So there is now an explicit door, and it is a SEPARATE PHRASE — never a default,
never inferred from "the user seems to want the whole pile":

```python
plan = sweep.review_expiry_plan(WORKSPACE, user_person_id=user_id,
                                include_reopened=True)
# ...and the SAME flag again on the apply — it is not carried on the plan object:
out = sweep.apply_review_expiry(WORKSPACE, user_person_id=user_id,
                                include_reopened=True)
```

What the flag does, exactly: it measures quiet against every movement type EXCEPT
the reopen. So a row whose only movement since capture is an `undo` is measured
from what it last actually did and can lapse again — while a row that was reopened
**and then genuinely touched** (re-worded, re-dated, re-owned, chased, adjudicated)
is still shielded by that touch. All other movement still shields. That is the
whole difference between a door and a bulldozer.

`plan["confirm"]` says so out loud when the flag is on — it names that the run
reaches rows the user personally put back, and that anything they have touched
since is left alone. **Show it verbatim like any other confirm and do not
paraphrase that clause away**; it is the only warning the user gets, and an ack
would arrive after the write.

On an ordinary CLOSED-door plan, `plan["n_shielded_by_reopen"]` is how many rows
the door WOULD have reached — i.e. how many are being held out by an undo and
nothing else. Say it when the user asks why the pile is not draining. Do not act
on it.

### E — the drain also runs daily, on its own

Since REVSCHED1 the expiry runs as a silent job inside the already-
registered `maintenance` task (`maintenance_dispatcher.MAINTENANCE_JOBS`,
`review-expiry`) — DAILY since UNCONFEXP1, served at the day's first fire,
before the morning brief (M's 2026-08-30 ruling: an unconfirmed extraction
nags for its short window — `UNCONFIRMED_NAG_DAYS`, default 2 days — and
then closes out on its own, superseding the old escalate-until-answered
posture). It plans internally, applies
when the plan is non-empty, and writes one receipt either way — the empty plan is
a silent no-op. Nothing about that path is yours to fire from a chat: the
dispatcher decides due-ness in code, and the registered prompt runs
`commitment_backlog_sweep.py review-expiry --apply`.

Three consequences for what you say to the user:

- when the job's `receipt_line` is non-empty, the next staff meeting / end-of-day
  reads THAT ONE LINE out verbatim and nothing else. It names the count, the
  window, the standing `undo`, and `needs your call` for what remains;
- the morning brief's CHANGED line discloses a lapse the same way every other
  brain act is disclosed: `change_feed` counts the written `review_expired`
  closures and renders ONE quiet line with the count and the `undo`
  affordance — only when something actually lapsed, never filler;
- the scheduled path never uses the door. It always runs the ordinary closed-door
  window, so a row the user put back stays put back until they say the door
  phrase themselves (the undo is movement, so it also restarts that row's
  quiet clock for a fresh window).

### What these two verbs are NOT

- **NOT a Drop.** A Drop is the CEO looking at one row and letting it go, and the
  workspace learns from that — enough of them and it proposes to stop capturing
  that counterparty at all. A bulk lapse carries no such judgment about anybody,
  so it feeds none of that learning. The per-row Drop on the queue is unchanged.
- **NOT a delete.** The capture stays in history.
- **NOT the inflow fix.** Said again because it is the sentence clients remember.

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

Fires on: 'clean up my commitments' and 'walk me through my backlog' — the
Guided clean-up section (cr1#2208): mail first, then big piles, then person by
person, one round at a time until the backlog is done or the owner stops.

Fires on: 'sweep my backlog', 'commitment backlog',
'backlog sweep', 'clear my commitment backlog', 'sweep my commitment backlog',
'find commitments i already finished', 'close out old commitments' — each of
which runs the full pass, Steps 1–6, with its one digest.

Fires on 'commitment amnesty' as well, and that one lands somewhere different:
the Amnesty section, not Step 1. Same skill, different door. No mail is read and
no digest is rendered — plan, confirm, apply. It used to trigger the whole
180-day fetch, which meant the one phrase that names a bulk clear was the slowest
way to get one.

Fires on 'review amnesty' — a THIRD door, and a different pile: the Review
amnesty section, for the unconfirmed captures in the needs-your-call queue. Same
plan/confirm/apply shape, no mail, no digest. The two amnesty phrases are not
synonyms and must never be treated as one: 'commitment amnesty' clears quiet
CONFIRMED work, 'review amnesty' lapses UNCONFIRMED guesses, and the module
refuses to let either reach the other's rows.

Fires on 'expire the review pile' (with or without a `past N days` bar) — the SAME
Review amnesty section as 'review amnesty', by the word a user reaches for when
they are thinking about a window rather than a mercy. It shipped with no door:
`expire` appeared in zero descriptions in the whole roster, so two independent
blind routing passes reached this skill zero times out of two on 'expire the
review pile past 30 days' while the number it names was already an honoured
parameter.

Fires on 'review amnesty including what I un-did' — the §0-3 DOOR, section D. It
is a separate phrase because it does something the ordinary phrase deliberately
will not: it reaches rows the user themselves put back with `undo`. Never inferred
and never the default — a request to clear the whole pile is not this phrase.
(Deliberately not written with the obvious bare word in quotes: the mechanical
routing matcher reads a quoted string in this section as a phrase this skill
CLAIMS, so quoting a generic word here to disclaim it is how you claim it. It
collided with two neighbours the first time this paragraph was written.)

Fires on 'drop everything from that meeting', 'drop everything that ingest captured' and 'drop everything that import captured' — a FOURTH door, the same Review amnesty section by its other verb: the ingest kill, for the unconfirmed cluster ONE bad import left behind. It argues from provenance, not from a date, so there is no window to say. These two phrases had no door at all until they were claimed here; the verb was reachable only by a user who first said 'review amnesty' and then read the manual, which is not a door.

Three things that phrasing is NOT. The fences are load-bearing because `drop` and `meeting` are the most contested words in this roster — and they are backticked here for the same reason `go back through my commitments` is below: a quoted phrase in this section IS a claim, and claiming a bare word would hand this skill every phrase that happens to contain it.

- **Not `process the meeting` / `meeting notes` (meeting-notes).** That turns a conversation INTO artifacts. This deletes nothing of the kind — it clears the guesses an extraction already wrote. If the user wants the write-up, they are not asking for this.
- **Not the queue's per-row Drop.** That is one row the user is looking at and has judged, and the workspace learns a per-counterparty suppression signal from it. This is a bulk lapse nobody adjudicated, it teaches the capture side nothing, and the module keeps the two apart on purpose.
- **Not a delete of the meeting, the transcript, or anything confirmed.** Only unconfirmed captures sharing that ingest's id are in reach, and a confirmed commitment from the same meeting survives it.
- **Not undoing the import itself (workspace-ingest / ingest-context).** This is the reason the stems say `captured` rather than `everything from`. To most people "drop everything from that import" means the whole import — the people, the projects, the copied files — and workspace-ingest is the only skill that can take those back. Run this verb on that request and it closes the commitment rows, leaves everything else standing, and reports a partial fix as a whole one. Both ingest skills now disclaim the captured-commitments sense in their own descriptions, and this one disclaims theirs; if the user wants the import gone, hand it over rather than doing the half you can.

If the user names a meeting but wants the work itself gone rather than the guesses, that is the confirmed pile and the wrong verb — say so and offer 'commitment amnesty' instead of clearing something they did not ask about.

Deliberately NOT claimed: `go back through my commitments` (backticked here on purpose — a quoted phrase in this section IS a claim, and claiming it is the whole problem). The catch-all
(workspace-manager) owns bare `go` as a navigation trigger, so that phrasing
matches two skills and routes to neither cleanly. A phrase that collides with the
default handler is not a trigger, it is a coin toss — the blind routing probe for
this family found it, and the honest fix is to stop advertising it rather than to
carve a hole in the catch-all.

Modifiers, not triggers (they ride a firing phrase, they never route on their
own — so they are named in backticks here, deliberately, because a bare generic
word is not this skill's to claim): `show me first` / `preview` / `dry run` for preview mode; `last N days` or `last N months` for the window; `age out at N days`
for the staleness bar; `past N days` — on the amnesty phrase only — for the bar a
bulk clear uses this run, floored at 7.

In-context replies, not triggers either — they are dispatched by the digest that
is already on screen, never by the router: `mark them all done` / `accept all`
(the looks-handled pile) and `drop all the quiet ones` (the gone-quiet pile).
Both are described in Step 6.

Every fence below is deliberately written on ONE line each. The mechanical
routing matcher reads a fence clause up to the first line break, so a phrase that
wraps onto the next line stops being a fence and starts being a trigger of this
skill's own — which is a collision, not a fence.

Does NOT fire on: 'triage my commitments', 'commitment triage', 'review my open commitments', 'show me my commitments', 'burn down my commitments' — all commitment-triage.

Does NOT fire on: 'weekly cleanup', 'clean up my workspace', 'clean up the workspace', 'tidy up', 'deep clean' — all cleanup, which is workspace maintenance and has nothing to do with commitments.

Does NOT fire on: 'show my list', 'whats on my list', 'my list' — show-my-reminders (the retired list's one-line answer).

Does NOT fire on: 'reconcile my sent mail', 'catch up my sent mail' — reconcile-sent, the daily forward pass over new mail since the cursor.

Does NOT fire on: 'scan for commitments', 'what am i waiting on' — scan-for-commitments creates items from sources; 'show waiting' (or Commitments in the Hub's Work tab) renders the actionable subset. This skill settles what is already open.

**Why the fence with commitment-triage is a real line and not a coin toss.** Both
surfaces touch the open set, and they answer different questions.
commitment-triage renders everything open, oldest first, and asks the user to
decide each row — no mail is read, nothing closes on evidence, and the answer is
always some version of what would you like done with these. This skill reads
months of mail history, closes what the evidence settles without asking, and
surfaces two piles commitment-triage cannot compute at all (duplicates already
open, and quiet items measured against a configurable staleness window). Cleaning
up is the verb for shrinking a backlog; triaging and reviewing are the verbs for
working through one. The two trigger sets share no phrase, and each description
names the other by name.

**And with cleanup.** cleanup's own fence already says a bare clean-up-a-thing
phrase is not its trigger — only workspace-shaped cleanup fires it. So the
commitment-shaped phrasing routes here, cleanup keeps the workspace-shaped
phrasing, and neither set contains a phrase from the other.

## What it does NOT do

- **No transcript re-scoring.** Meeting-sourced items cannot be settled by mail,
  and re-reading transcripts for completion signals is not this build. Those items
  are served by the quiet and duplicate piles, and the digest says so — on a
  mature workspace they are most of the pile.
- **No automatic merges, ever.** Two items looking alike is a judgment call, not
  an evidence call.
- **No bulk verb for the duplicate or looks-handled piles beyond accept-all.**
  Amnesty reaches the quiet CONFIRMED pile and nothing else; accept-all reaches
  the looks-handled pile and nothing else; review expiry and ingest kill reach
  the UNCONFIRMED pile and nothing else. There is no wholesale merge and no
  wholesale auto-close, because volume is the reason a pile gets one verb and
  judgment is the reason the others cannot have one. The module refuses a foreign
  row rather than restamping it, and each verb's reach is checked against the
  live substrate at write time — not against the list it was shown.
- **No crossing between the confirmed and unconfirmed piles, in either
  direction.** An amnesty can never clear an unconfirmed capture and a review
  expiry can never close real work. That is enforced in the module, not here:
  prose is advice, and a bulk verb needs a contract.
- **No deletes.** A "gone quiet" item is closed, reversibly, and its capture stays
  in history.
- **No cursor movement.** The daily passes' window is untouched.
- **No schedule.** It cannot be set to run on its own, and it registers nothing.

## Gotchas

- **A big "ignored N older messages" number is the safety check working**, not
  breakage. Across a wide window most mail predates most promises, and a message
  that arrived before the promise cannot be evidence that the promise was kept.
  `receipt["summary"]` already says this in plain words — do not apologise for it.
- **A quiet run is explained, not guessed at.** If almost nothing was reachable,
  the coverage block says how many items have nobody attached and how many have no
  email trail. That is the answer, not "nothing to do".
- **The cap is not a failure.** When `has_more` is True the digest says where it
  stopped and the same phrase again resumes from there.
