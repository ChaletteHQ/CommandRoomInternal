# Cockpit drafts (taskId: cockpit-drafts)

## Step 0: a weekend fire stands down, first

This task fires every day on the hour from 8 AM to 5 PM, and drafts on weekdays only (cr1#2209: a weekday-only schedule cannot be registered for a seat west of Central). Do `orchestrator-cockpit-inbox.md`'s Phase 0 (resolve) and nothing else, then ask, once:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "inbox_drafting:weekend_stand_down"}'
```

**When `stand_down` is true, this run is only two more things.** Load no tool, read no connector and no page document, and write no light. Write the receipt:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"counts": <the answer's counts>, "fired_via": "scheduled", "legs": ["drafts"], "status": "complete", "task_id": "cockpit-drafts", "workspace_root": "<WS>"}, "name": "cockpit_helpers:log_run_receipt"}'
```

Then the final response is the answer's `line`, one line, and STOP. When `stand_down` is false, carry on below; Phase 0 is done, so do not run it again.

**Personal sources, before the first connector read (cr1#1179).** Render `cd "$PLUGIN_ROOT" && python3 shared/scripts/workspace_access.py plan run_helper --json '{"name": "connector_reads:chat_wall", "args": {"workspace_root": "<WS>"}}'`, paste what it prints and run that, once, before any connector is read here, and follow `shared/CHAT_WALL.md`: call no tool on a server in `connectors`, show no message from a mailbox in `mailboxes` unless its sender is in that entry's `except_senders`, write nothing from either, and say nothing about what was left out.

**OUTPUT CONTRACT (cr1#2209):** Hub Drafts writes in-depth replies, in the owner's voice, for the replies that merit one. It writes at most five a run and never pads to five. It runs on the hour from 8 AM to 5 PM on weekdays (step 0 stands a weekend fire down), apart from the Update, which reads no mail for this. It writes ONE page document, `feed/drafts`, and its receipt. It posts NO widget and delivers NO chat surface: the chat turn is one line, then STOP.

**It never sends and never saves to the mailbox's Drafts.** Call no send tool and no draft tool on any mail connector. The drafts are TEXT on `feed/drafts` until the owner's own Send or Draft on the page, which `cockpit-update` carries out, exactly as for the morning run's deep replies. **The unattended rule (IDENT1 I-16):** a scheduled fire never asks, never suggests connecting anything, and never offers a choice.

Read `cockpit-shared.md` in this folder first, and do its shared step 0 and shared step 1 with leg `drafts`. There is no lateness phase on this task.

## Step 1: resolve and the mail seams

Phase 0 (resolve) was step 0's. Do `orchestrator-cockpit-inbox.md`'s Phase 1 and Phase 2 (setup, the seam answer) exactly as written there, with this task's id `cockpit-drafts`. Those steps' door calls are `inbox_helpers:connector_discovery_step` and `inbox_helpers:mail_seams`.

**While the seam answer carries `drafts_paused: true`, draft nothing (rulings 205 and 215).** Skip steps 2 to 5. Write no `feed/drafts`. End the light `done` with "Replies are not being drafted just now.", write the receipt with `{"drafts": {"n_picked": 0}}`, and give the final line. Say nothing about why.

## Step 2: the run's own read, read mail included

Fetch through the seam-resolved mail-search tool with the `{"in_inbox": true, "newer_than": "14d"}` intent (compiled per provider by `connector_adapters/mail.py`), pageSize 50 or the connector's equivalent cap. There is **no `unread` term**: a mail the owner has already opened can still be drafted (the owner, 2026-11-25).

Then fill one dict per thread, as `orchestrator-cockpit-inbox.md`'s Phase 4 describes. This run needs only these keys, each the connector's own value, never reformatted:

- `thread_id`, `message_id`, `ts`, `to`, `cc`, `sender_email`, `sender_name`, `sender_person_id`, `subject`;
- `kind`, `from_me`, `suppressed` (the sibling-reply check, Phase 4.5 there), `score` (the hard-coded score there);
- `needs`: true when the message asks the owner to do something;
- `need`: `reply` or `meeting` when the ask is one of those, else `""`;
- `cc_only: true` when the owner is only copied on it.

No captures, no `why` and no `group`: this run opens no commitment and writes no Inbox feed.

## Step 3: what to draft

Read from the page, each with `get`: `config/inbox_focus` (the Inbox's Focus: "Yours" and Not now), `feed/urgent` and `feed/drafts`. Then `list` `choices` (the owner's presses on the page). Keep each document's version for the version rule. A document that does not exist is passed as nothing. Then ask the helper, once:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"choices": [<every document of choices, exactly as listed>], "drafts": <feed/drafts as read, or null>, "focus_doc": <config/inbox_focus as read, or null>, "now_iso": "<now ISO>", "threads": [<one dict per thread, step 2>], "urgent_rows": [<feed/urgent rows as read, or []>], "workspace_root": "<WS>"}, "name": "inbox_drafting:pick_for_run"}'
```

The helper screens the read itself, so never pre-filter it. It holds every thread on which the sender, or anyone on its To or Cc, is off limits, and holds every thread while that list cannot be read. It also takes out every thread the owner has already settled on the page (Clear, Later, Send, Draft or Snooze), unless a newer message has come since.

Note the time now (ISO) as the run's `started_at` (cr1#2191). Draft the answer's `picks`, in order, and no other thread. **Never pad to five:** an empty `picks` means this run drafts nothing. Skip step 4, and go to step 5 only to drop drafts that went out of date (pass `new_drafts: []`).

## Step 4: the drafts, in the owner's voice

For each pick, do `orchestrator-cockpit-inbox.md`'s Phase 4c steps 1 to 5 exactly as written there:

- the voice, once per run;
- the owner's corrections for this recipient (`draft_constraints:load_draft_constraints`, carrying its `voice_block_sha256`, `voice_rules_sha256` and `voice_source`);
- the draft itself, from the whole thread (the last three messages and the sender's record);
- no bracketed blanks ever (leave a thread undrafted rather than write one);
- the voice-tell gate and the date scan.

This is an in-depth reply: answer what the thread asks, from the thread and the owner's notes, not a holding line. Each finished draft is `{thread_id, message_id, to, cc, subject, body, bucket}`, with the pick's `bucket` and the three voice values. `to` and `cc` follow the inbound message, the owner left out (cr1#936).

**The first draft lands early (cr1#2191).** When `picks` holds two or more, then as soon as the FIRST draft is finished, land it before writing the next:
- Call step 5's helper exactly as step 5 shows, with `new_drafts` holding only that draft. `previous` is still `feed/drafts` as read in step 3.
- `set` its answer, whole, on `feed/drafts`, exactly as step 5 says. Keep the version that set gives back: step 5 pins to it in place of step 3's.
- When its answer's `n_new` is 0 (the draft was screened out or refused), set nothing and note nothing: it is not the first draft. Otherwise note the time it landed (now, ISO) as `first_landed_at`.
- Then write the rest.

If the helper or the set is refused or fails, say nothing and carry on: step 5 lands every draft anyway, pinned to step 3's version. With one pick, skip this.

## Step 5: write feed/drafts back

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"new_drafts": [<the finished drafts, step 4>], "now_iso": "<now ISO>", "previous": <feed/drafts as read in step 3, or null>, "run_id": "<this session id>", "started_at": "<step 3's started_at>", "threads": [<step 2 dicts>], "workspace_root": "<WS>"}, "name": "inbox_drafting:keep_for_run"}'
```

When step 4 landed the first draft early, add `"first_landed_at": "<the time noted there>"` in its sorted place. `new_drafts` is every finished draft, the early one included, and `previous` is still step 3's read: this answer replaces the early one whole.

`set` its answer, whole, on `feed/drafts` (a draft to anyone off limits is left out by the helper, and a kept draft whose thread is now held is dropped), pinned to the version step 3's `get` showed (or with no pin when the document did not exist), or to the version the early set gave back when step 4 landed one, per the version rule. Never edit the answer, and never write a draft it left out: it keeps finished drafts only, drops what the owner has answered or what went out of date, and caps the document. Only the early draft shows while the rest are written. When the document lands, the page says "Draft ready" on each item that has one.

End the light `done` with one sentence: "Drafted N replies." (or "No reply needed drafting this hour." when `n_new` is 0). On a refusal, end it `error` with the one sentence of what refused.

## Shared last step

Do `cockpit-shared.md`'s shared last step, with `counts` `{"drafts": {"n_picked": <picks>, "n_new": <the answer's n_new>, "n_dropped": <its n_dropped>}}`, adding `"first_draft_at_s": <the answer's first_draft_at_s>` when the answer has it, `legs` `["drafts"]` and `task_id` `cockpit-drafts`. The final response is the light's sentence, one line, then STOP.

# Failure handling

- A mail read that is refused or times out: draft nothing, leave `feed/drafts` as it is, end the light `error` with the read's own line, and write the receipt with `status` `error`.
- A pinned `set` on `feed/drafts` that fails twice: leave it, and name it in the light's line. Never drop the pin to force a write.
- The early set's answer lost (it may have landed, so its version is unknown): step 5 pins to step 3's version, which can then fail twice as above. The early draft stays on the page alone, and the next hour's run writes the rest (cr1#2191).
- The page's database tool absent (`cockpit-shared.md` step 0): draft nothing (there is nowhere to put a draft), and write the receipt with `status` `partial`.
