# Maintenance on the script (R8)

The maintenance fire's script path: the steps of the merged branch that need no connector and no judgement, done in code on the computer by `shared/scripts/maintenance_script.py`, and each job that does need one handed to you as a part. R8 S1 and S2 build it; R8 S3 puts this list in front of the merged branch (`maintenance_dispatcher._script_first_steps`, step S between M0 and M1), which stays below it, unchanged, as the fallback.

**Every script line** comes from the door, never typed:

`PREFIX python3 shared/scripts/workspace_access.py plan script maintenance_script <verb> --json '<args>'`

It prints the line for the computer. Paste that line into `mcp__remote-devices__device_bash` unchanged. The computer answers ONE line, `SCRIPT maintenance <verb> {...}`: read its `next` and do what the table below says, and nothing else. A door that refuses to render a line (`DEVICE_REFUSED`), or an answer that is not that one line, is `next: fallback`.

| `next` | What the run does |
|---|---|
| `claim` | render `claim` with `{"nonce": "<the boot's nonce>"}` |
| `run` | render `run` with `{"run_id": "<the claim's run_id>"}` (again, while it answers `run`) |
| `part` | run the next of the run's `parts` (step 4), then render `part` with `{"arg": "<its code>__<word>", "run_id": "<run_id>"}` |
| `finish` | render `finish` with `{"run_id": "<run_id>"}`, or with `{"m3": true, "run_id": "<run_id>"}` when a part left something for M3 (step 5) |
| `m3` | run the merged branch's M3 with exactly the answer's `m3_args`, plus `connectors_unreachable` and `searches_empty` as the parts' blocks said; then the fire is over |
| `done` | the fire is over: the final message is empty, or exactly `Done.` |
| `retry` | render the same verb again, once |
| `fallback` | end this script run, then follow the merged branch from M1 (below) |

**The steps.**

1. `boot` (no args). It asks the fire's four guards and answers a `nonce`. A guard that is hit is a fallback, never a decision here: the merged branch decides as it does today.
2. `claim` with the nonce. It asks what is due (`catch_up_plan`, with the run mode the door forwards) and, when the plan holds the fire's start marker, lands it. `root_blocked` writes this fire's one stop record and answers `done`. `skip_served`, or a slot another fire won, lands the skip receipt and answers `done`. `nothing_due` answers `finish`. `run` answers the `run_id`, `check_listing` (M1b: when true, list the scheduler's chats and ask `chats_state` exactly as M1b says) and `model_jobs`.
3. `run` with the run id. Every `script` job through `run_job`, and `cleanup` (its plan, then its writer), in the plan's order, each scored beside the data with `score_door_job`, then M2b's two sweeps. Each job in `model_jobs` (a connector read, a composition, a scheduler call) is planned here: a plan with `ready` false is left due, and a realign with nothing due is scored quiet; the rest come back in `parts`, in order, each with its `code` and its `plan`. Out of time, it answers `run`: render `run` again. Each job's own seconds are in `job_s`.
4. Each part, one at a time, in order: follow that job's block in the merged branch's M2 (below), using the part's `plan` (asked by the `run` call, beside the data) as the block's PLAN answer and skipping the PLAN line (when `plan` is null, run the PLAN line as written). Do its CONNECTOR or COMPOSE step here, every time its connector is loaded, and its WRITE lines through the door exactly as the block says: the job's data rides only the block's `args_file`. Do NOT run the block's SCORE line: where the block says "Score it with score_door_job (SCORE below)", do not go to SCORE or M3; come back and render `part`, which scores it. Then render `part` with the part's `code`, two underscores, and ONE word:
   - `wrote`: its writer ran (its skip receipt included). The script scores it beside the data.
   - `refused`: its writer answered ok false, ran false, or a non-zero returncode.
   - `quiet`: its plan said nothing was due (the block's `nothing_due`). Only schedule-realign has one, and only a part whose `plan` was null can meet it: `run` already scored a realign whose plan it read as quiet.
   - `due`: the block left it due (no tool loaded, a read that errored, `ready` false).
   It answers `part` while any are left, then `finish`. A part never rendered is filed due at `finish`.
5. `finish` with the run id. The ONE `maintenance_run` receipt, with the same writer and the same arguments as M3, landed through `append_jsonl`. It answers `done`. When a part's block said to name a category under `connectors_unreachable` or a search under `searches_empty` (words only the model holds, which no script line can carry), render `finish` with `"m3": true` instead: it lands nothing, ends the script's run, and answers `m3` with the receipt's arguments, and M3 as written lands the one receipt with those two added. When M3's own line is refused or its append answers ok false, end all the same and render nothing more to the script: its run is over, each job's receipt stands, and the next fire's M1 plans what is still owed.

**Ending a script run before the fallback.** When `boot` never answered (a runtime without the script refuses its line), there is nothing to end: go straight to M1. Otherwise, on `fallback`, when the answer carries a `run_id`, render `fail` with `{"arg": "<a code>", "run_id": "<run_id>"}`; when it carries only the boot's nonce, render `stop` with `{"arg": "<a code>", "nonce": "<nonce>"}`. The code is one of `stopped`, `plan_failed`, `claim_failed`, `receipt_failed`, `guard`. Either writes one stop row and no receipt, and answers `fallback`. A run that already ended with the fire's receipt (`finish` or a skip) answers every later verb `run_ended` with `next` `done`: end, the receipt stands. A run handed to M3 (`finish` with `m3`) answers `run_ended` with `next` `m3` and its `m3_args`: run M3 once with them, then end. Neither ever leads to the fallback, so one fire never lands two receipts. Then follow the merged branch from M1, carrying the `fire_id` from the last script answer that had one (`claim`'s, `fail`'s or `stop`'s) as `"fire_id"` in M1's args, so the fallback holds the same slot. Nothing the script wrote is undone: each job wrote its own receipt through its own writer, and the fallback's scoring reads them.
