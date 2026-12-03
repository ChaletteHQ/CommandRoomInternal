# Hub work (taskId: cockpit-work)

**OUTPUT CONTRACT (MANDATORY):** this run drains the Hub's job list: the work a press on the page asked for (cr1#1801). It posts NO widget and lands NO page of its own: the chat turn is one line, then STOP.

**What it is.** A press that starts slow work (Prep this one today; Process and Enrich next) writes one document, `jobs/<meeting key>.<kind>`, to the page's database. This run takes the waiting jobs one at a time, does each one's work, and ends each one done or failed with its line. It runs ten to each hour, 7:50 AM to 5:50 PM, and a press on the Hub also starts it at once (cr1#1801: a scheduled run cannot start another task, so nothing else wakes it). A run with nothing waiting ends in one line. Read nothing else to do it: not `cockpit-shared.md`, not another task's file, no writing rules and no context loader. A kind's own steps are read only when its job is taken.

## 0. Is it the weekend? Ask once, first

This task fires every day, ten to each hour from 7:50 AM to 5:50 PM, and its scheduled fires work on weekdays only (cr1#1801, as Hub Drafts, cr1#2209: a weekday-only schedule cannot be registered for a seat west of Central). A press the owner makes on the Hub always runs, weekend or not (Coord M30's ruling on #2432). A run cannot tell its own fire from a press, so the job list decides at step 1b: a job waiting there is a press. Before anything else, ask once and keep the answer's `stand_down`:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "inbox_drafting:weekend_stand_down"}'
```

Never say that answer's own `line`: it is Hub Drafts'.

## Fixed, never chosen

- **`<WS>`** is the `ws` field of the device's discover answer (the bootloader's Step 1.3). **`<RT>`** is the runtime the bootloader resolved. Every device call below is rendered and run the way the bootloader renders its own.
- **The run's id, where it runs, each job and its check** are what step 3 answers. Never this session's id, never a job typed from the page's data.
- **No time and no version is typed.** Each command reads its own clock, and every write is pinned in code to the version the read showed.
- **Nothing is kept for later in a folder.** A file a read saved belongs to this shell and this step. What a later step needs is handed to it as the answer gave it, with its check.
- **Never switch a task on.** A paused task stays paused (ruling 120).
- **The run mode** is `scheduled` unless a human message exists in this session, then `manual`. Pass it as `fired_via`.

## 1. The page

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_helper --json '{"args": {"workspace_root": "<WS>"}, "name": "cockpit_helpers:load_config"}'
```

`found: false`: the whole turn is "No Command Room Hub is set up for this folder." STOP. Load the page's database tool (`ArtifactData`; a listed deferred tool counts as present) and use the answer's `url`. With no such tool, the whole turn is "The Hub page could not be reached from this run." STOP.

## 1b. Anything waiting? One read, then stop if not

This task fires eleven times a day, and most fires find nothing, so the first page read is one: `list` on `jobs` with `out_dir` set to a new folder `<scratch>/peek`, its answer saved there as at step 2 below. Then:

```bash
python3 "$RT/shared/scripts/cockpit_helpers.py" work-peek --reads "<scratch>/peek"
```

`waiting: false`: read nothing else, load no other tool, write no light, and write the receipt:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"counts": {"jobs": 0, "weekend": <1 when step 0's stand_down was true, else 0>}, "fired_via": "<scheduled or manual>", "legs": ["work"], "status": "complete", "task_id": "cockpit-work", "workspace_root": "<WS>"}, "name": "cockpit_helpers:log_run_receipt"}'
```

The final response is exactly "Weekend: Hub Work runs on weekdays." when step 0's `stand_down` was true, else the peek's `line` ("Nothing is waiting."); STOP. `waiting: true`: carry on, weekend or not: a job waiting is a press the owner made, and a press always runs.

## 2. The page's reads: three reads in one turn

All three into files, each with `out_dir` set to the same NEW folder in this session's own scratch (`<scratch>/page-<n>`, a fresh `<n>` every time this step runs): `list` on `jobs`; `list` on `status`; `query` on `choices` with `where: [["applied", "==", false]]`. Each answer lists the documents it saved, each with its version: save each answer, exactly as it came, as its own file directly in that same folder (for example `answer-1.txt`). Never retype it and never put a version into a call yourself; the code reads it there. An empty collection answers one line (`No documents matched in collection "<name>".`): save that line as its answer too. It is an empty list, not a failure, and the proof that nothing is there.

## 3. The start, HERE in this shell

```bash
python3 "$RT/shared/scripts/cockpit_helpers.py" work-start --reads "<scratch>/page-<n>" --out "<scratch>/start-<n>"
```

On this run's second and later starts, add `--run-id '<the first start's run_id>'`, so the run keeps its own light.

It reads the saved page in code and prints one JSON line. `ok: false`, or `stop: true` (another run holds Hub Work now): the whole turn is its `line`; STOP, writing nothing. Otherwise send each list in `batches` as ONE `batch`, in order, as it came: first the run's own light, alone (refused: another run claimed first; the whole turn is "Hub Work is already running, so this run left the list to it." STOP), then the list's own writes: the jobs it ends as failed (past their tries, or not made by the Hub), the ended jobs it clears (done or failed, past two days or past the fifty newest), and the claim of the next job. `nothing: true`: after sending its batches, the whole turn is its `line` ("Nothing is waiting."), or on a later start the run's last line (step 7); STOP.

**The claim is never redone.** The list's batch refused because a job changed means another run took it: do no work, and go back to step 2 for the next job. This is the one write where the version rule's "redo once" does not apply.

## 4. The job

The answer's `job` and `check` are this job as claimed. Pass both, as they came, to every call below that takes them: a call refuses a job that does not match its check.

## 5. Carried presses first

Step 3's answer says, in code, what to do with the presses that wait for this job's meeting (`carry`).

- `by_update: true`: an update is running, and these presses are its to save. Save nothing, do no work, and end the job at step 7 with `{"wait": <carry's line>}`. That puts it back on the list untouched, and it is taken again after its five-minute back-off, by this task's next hourly run or a press that starts it. Nothing wakes it sooner.
- `save` not empty: save exactly those presses, this worker's own two calls, before any work. Copy nothing from the Update's file.

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"fired_via": "<scheduled or manual>", "page": [], "run_id": "<step 3's run_id>", "waiting": [<carry's save, exactly as given>], "workspace_root": "<WS>"}, "name": "cockpit_helpers:update_claim"}'
```

Send its `batches` as ONE `batch` as they came. Then:

```bash
python3 "$RT/shared/scripts/workspace_access.py" run_writer --json '{"args": {"fired_via": "<scheduled or manual>", "n_more": <update_claim's n_more>, "page": [], "run_id": "<step 3's run_id>", "waiting": [<carry's save, exactly as given>], "workspace_root": "<WS>"}, "name": "cockpit_helpers:update_save"}'
```

Send its `batches` as ONE `batch` as they came. This worker makes no rebuild: the page documents those presses change are rebuilt by the next Hub Update, which builds everything on its hourly run. When `update_save` answers `next: detail` (a send, a draft or a "Missed something?" search waits on a connector), do not run that part here: end the job with `{"wait": "This meeting's send or search waits for the next update, so this job waits for it."}`. An `ok: false` from either call ends the job with `{"error": "<its line>", "retry": true}`.

Nothing else saves a press. Say `carry`'s `line` in the run's last line.

## 6. The work, by kind (one line each)

Before the first job's work in a run, read the brain file the way the bootloader's point 4 says (this task skips it there, so a fire with nothing waiting reads nothing).

- **`prep`**: make the fourteen-day calendar read that `orchestrator-cockpit-prep.md` § "The whole run in one call" step 1 makes (its second read, unchanged). Then run `cockpit_helpers:work_prep_pick` (`job`, `check`, `run_id`, every event of that read), `morning_brief_helpers:prep_leg_plan` with its `meetings`, and `skills/call-prep/SKILL.md` for each meeting in `generate`. Then make that section's one call, `cockpit_helpers:prep_all`, with `"task": "work"` and the fourteen-day read in `week`; its answers stay in Hub Work's own folder and it sets no light. Pull its parts with `cockpit_helpers:refresh_part` and `"task": "work"`, and `set` `feed/today` as that section says. Never `config/prep_one`, never Hub Morning's light.
  - A refusal is the job's result `{"refused": <its line>}`.
  - A meeting the plan lists in `reuse` is `{"already": true}`.
  - A brief written is `{"done": true}`.
  - A run that raised is `{"error": "<why>", "retry": true}`.

Every other kind ends the job failed with "This kind of work is not ready yet, so nothing was done."

## 7. The job's end, HERE in this shell

First read the page again, as step 2 does, into a new folder `<scratch>/page-<n>` (`list` on `jobs` and `list` on `status` are enough here). Then:

```bash
python3 "$RT/shared/scripts/cockpit_helpers.py" work-finish --reads "<scratch>/page-<n>" --out "<scratch>/finish-<n>" --job '<step 3's job>' --check '<step 3's check>' --run-id '<step 3's run_id>' --result '<step 6's result>'
```

On the run's last job (this was its `max_jobs`th start), add `--last --done <jobs ended done in this run, this one included> --failed <jobs ended any other way, this one included>`: it also sets the run's light done with those counts.

Send each list in its `batches` as ONE `batch`, as they came. `state: lost`: the job was taken over or ended by another run; it is left alone. A job that failed does not stop the next. Then go back to step 2 for the next job, at most `max_jobs` (step 3's answer) starts in one run, and end with one line: what was done, and what failed with its line.

## Errors

An answer with `ok: false` from any call after step 3: end this job with `{"error": "<its line>", "retry": true}` at step 7, then go on to the next. The run's own light never stays on running: a start with nothing left sets it done, and so does `work-finish` with `--last`.
