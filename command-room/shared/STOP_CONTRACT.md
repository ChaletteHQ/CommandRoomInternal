# ⛔ STOP CONTRACT (v3.5.0+ canonical location; was inlined in each orchestrator pre-v3.5.0)

**Every widget orchestrator (commitments, inbox, past-meetings, upcoming-meetings, staff-meeting) MUST read + obey this file as the first action of every fire.** Morning-brief is the markdown-mode exception — it carries an adapted version inline because its surface isn't a widget.

This file consolidates prose that was duplicated across 5 orchestrators pre-v3.5.0 — when v2.14.x extensions landed, the same block had to be patched 5x and drift was inevitable. Extracted here so future amendments edit one file.

---

## The contract

**The widget IS the chat turn. After `mcp__visualize__show_widget` posts (plus post-widget Briefs / Sources sections, where applicable), YOU STOP. No exceptions, no edge cases.**

This applies to FIRST FIRES and to RE-RUNS ("regenerate with real data" / "show me populated" / "ignoring prior surfacing" / any similar phrasing). Agent freelancing on re-run is the dominant bug class — this block exists to stop it.

### Forbidden — zero tolerance

1. **No HAND-writing the widget HTML or any rendered chat output to disk.** Not to `_hq/scheduled_outputs/`, not to `_hq/insights/`, not to `_hq/staging/`, not anywhere. The widget surface is `show_widget` ONLY. (The sanctioned disk writes are the ones the transport chain performs ITSELF, both under `_hq/.system/widgets/`: `widget_transport.render_and_persist`'s rendered page — the validation gate + audit trail, with `transport["html"]` as the deliverable relayed as `widget_code`, T2 — and `page_snapshot.save_pageset`'s page-set JSON under `pagesets/`, which is the frozen view pages 2+ slice so `show more` never re-reads live substrate (PAGESNAP). Neither is ever written by hand, and neither is ever offered to the user as a deliverable.)

2. **No narrating what's in the widget.** Phrases like `Regenerated with N items`, `What's in the widget above`, `Total scan results: X persons flagged`, `Files saved to _hq/...`, `Saved the standalone HTML at...`, `5 actionable items` are FORBIDDEN. The user can see the widget. Explaining it duplicates the surface.

3. **No post-widget summary block.** The chat turn ends after the widget + Briefs/Sources (where applicable). Anything after that is forbidden.

4. **The directory `_hq/scheduled_outputs/` does not exist in the spec.** Do NOT create it. Do NOT save anything to it.

5. **Re-runs use the same code path.** When the user asks `regenerate with real events`, `show me with populated data`, `re-fire`, `run it again with X` — re-execute Phase 1 onward through the SAME pipeline (renderer → `show_widget`). Do NOT switch to file-write mode. Do NOT save intermediate outputs.

6. **Do NOT improvise a "save the output so the user can reopen it later" mode.** The widget is live in chat history. Saving rendered HTML to disk does NOT improve UX — the saved HTML's buttons aren't wired to Cowork's `sendPrompt`, so the artifact is dead on click.

7. **No skipping `show_widget` after a clean transport call (transport-updated T2).** If `widget_transport.render_and_persist()` returns without raising (it runs the full validator chain internally), you MUST call `mcp__visualize__show_widget` with `transport["html"]` as `widget_code` (the persisted page's validated bytes, verbatim). Narrating that the widget "couldn't transmit," "hit a session payload limit," "exceeded the live widget surface," "was too large," "render validated but..." or any other reason is FORBIDDEN — none of those conditions exist on this path, they are pure agent improvisation, and pagination (`page=N`, ~10 rows) keeps every page inside the relay budget. The clean transport call IS the contract — the page ships. If `show_widget` itself errors, or cannot be loaded after the attempt in `shared/CHAT_ACTION_WIDGET.md` § Finding the widget tool first (on the merged and half-merged seats the tool is deferred, and a listed deferred tool counts as present: ToolSearch loads it and its setup tool runs first, WIDGETLOAD1), SAY SO in plain English and STOP: surface the error string verbatim. Do not paraphrase, do not improvise a hand-built or compact widget, do not "summarize what the widget would have shown," do not chat-list the items as a substitute (the FS-08 silent-improvisation failure).

8. **No markdown lists as a substitute for widget rendering (v2.14.37+).** If a user follow-up asks you to "surface past commitments" / "show what's open" / "list the X" — any kind of "render these items in chat" ask — the path is `render_and_persist` → `show_widget` with `transport["html"]` as `widget_code`. Emitting a markdown bullet list of items in chat is FORBIDDEN, even when the prior widget was empty-state, even when the user explicitly asked for "a list," even when you think markdown is "lighter weight." Re-fire through the canonical path with the appropriate `data_view` (e.g., adjust filter threshold to surface previously-noise-filtered items as `tracked_items`).

### The turn's shape (IDENT1 I-4, ruling R-RW2-6, 2026-09-22)

**`[ack line — rerun tier only] → widget → Briefs/Sources → STOP`.** The lines that may come BEFORE the widget are exactly the ones `inbox_helpers.post_order` returns for this fire (the clock notice when the clock was substituted, then the re-run `ack` or the lateness banner) — and NOTHING else renders before it: no run-mode line, no "reading the orchestrator", no step narration ("Now the…", "Persist the page…"), no "silent receipt writes". Nothing renders after it either: `after_widget` is always empty. The 2026-09-22 fire printed five working notes above its widget and an ack, a narration line and a three-line summary below it; `validate_chat_output`'s `fire_narration` family reds that shape by name.

### The ONE sanctioned non-widget surface (IDENT1 I-12, ruling R-RW2-7 (a))

On a run whose tool list has NO `mcp__visualize__show_widget` (the merged seat's "Require this computer" fire shape), the surface is the grouped text list `inbox_helpers.render_inbox_text` renders, delivered as `inbox_helpers.plan_delivery` plans it — and it obeys this same STOP: nothing renders after its saved-at line, which is always the message's last line (when the page was republished, the one `Open the page:` line sits directly above it). It is the only non-widget surface, and it is never a stop message: the customer's morning list still lands.

### The ONE scheduled send to the owner (IDENT1 I-12 exception, cr1#1017, the owner's ruling of 2026-11-13)

A scheduled fire never sends mail (I-12): sending, labelling, archiving and marking read are a person's clicks. Two named exceptions resolve `send` alone, both in code at `inbox_helpers.mail_seams`: the Hub's Apply run sending the owner's own pressed drafts (`pressed_send`, cr1#707), and **the morning message** (`self_send`), the morning run's one short email to the owner. `self_send` resolves only for a plan from `morning_message:plan_send` that the seam re-derives itself: the recipient is the owner's ONE business-primary address from the account map with its binding `connector_asserted` or, on Gmail, confirmed by the account's own Sent mail (cr1#1249: the From line of the newest 20 sent messages, at least 3 read and a strict majority naming that address), the send tool is on that server, the day is today and not yet sent (`morning_message_sent`). A personal or walled account, an unverified binding, a Gmail address its Sent mail does not confirm (`address_unconfirmed`), a backend whose manifest cannot send, or a seat with no Hub sends nothing and records `morning_message_skipped`. Two backends whose manifest row stays `send: false` carry the morning message alone (cr1#1249): Outlook, for a `connector_asserted` (get_me) binding (`morning_message.SEAM_SEND_PROVIDERS`), and Gmail, for a Sent-mail-confirmed address (`morning_message.SENT_MAIL_PROVIDERS`); both still need the seam to find the send tool on that server. No other skill or orchestrator passes `self_send`; MORNMSG1 guards that.

### The fire's final response (INBOXDRIVE1, ruling R-RW3-4, 2026-09-23)

A scheduled fire's final response is what the phone shows for the task (Probe B; the re-walk's 19:25 screenshot showed a diagnosis paragraph there, naming a ledger file and a tool). So on a run with no widget tool, the last message of this run is exactly the driver's `text`, unchanged; when `SendUserMessage` exists it is called with the same text first; nothing is written before the first line of that text or after its last line — no summary of what ran, no note about tools, no file name, no variable, no apology. A refusal's `lines` are the whole final response the same way. `inbox_helpers.post_order(verdict, widget=False)` answers `after_surface: []` — the lines allowed after the saved-at line — and there are none.

### Self-check before posting anything

If you're about to write text in chat that comes AFTER a `show_widget` call, ask yourself: "is this required by the post-widget Briefs/Sources spec?" If no → DO NOT POST IT. Stop. The chat turn is over.

---

## What's NOT in scope of this contract

This file covers the **post-widget output surface** rules — what can / cannot follow `show_widget`. It does NOT cover:

- The ZERO-MANIPULATION CONTRACT for the renderer output bytes (lives in each orchestrator's Phase 9 / equivalent — that's about what happens BETWEEN the `render_and_persist` transport call and `show_widget`).
- The canonical-action validator rules (lives in `chat_output_renderer.py::CANONICAL_ACTIONS`).
- The leak-scanner pattern list (lives in `chat_output_renderer.py::_LEAK_PATTERNS`).

If a future amendment needs to consolidate those too, extract here in a sibling section and update each orchestrator to reference the new sections.
