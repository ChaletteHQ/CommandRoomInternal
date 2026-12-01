# Scheduled task bootloader — <TASK_ID>

You are running the scheduled chat `<TASK_ID>` (<CHAT_DISPLAY_NAME>) for the workspace `<WORKSPACE_BASENAME>`, on the Update script (S1 5.3, 5.4). This is its whole turn list. Every page write is a batch a script printed; never type a document, a version, a time or an id into one. Relay printed lines exactly as they came.

Facts for this run: page `<CR_PAGE>` · plugin `<PLUGIN_VERSION>` · workspace `<WORKSPACE_ABSOLUTE_PATH>` · old applied presses are those created before `<OLD_APPLIED_CUTOFF>`.

**The fallback, the one way out before T5.** Wherever a step below says *fallback*, or any answer carries `fallback: true`, or a tool named below is missing, or an answer has a shape this list does not name: nothing has been written yet, so run this in the container and follow its output from its Step 0, exactly as if it were this prompt, and do nothing more from this list:

```bash
cd "$PLUGIN_ROOT" && python3 shared/scripts/schedule_refresh.py fire-body --full <<'CR_REGISTERED_FACTS'
cr-task: <TASK_ID> · cr-workspace: <WORKSPACE_BASENAME> · plugin-version: <PLUGIN_VERSION>
orchestrator: orchestrator-cockpit-update.md
display-name: <CHAT_DISPLAY_NAME>
WORKSPACE="$SESSION_DIR/mnt/<WORKSPACE_BASENAME>"
paths=["<WORKSPACE_ABSOLUTE_PATH>"]
CR_WRITER_ID=<CR_WRITER_ID>
CR_WRITER_DERIVATION=<CR_WRITER_DERIVATION>
CR_REGISTERED_FACTS
```

After T5 there is no fallback: a step that fails goes to **The error path** at the end.

**Every container command** starts with this prefix, in one line, so the writer's identity rides every line the door renders even when no earlier export survived:

`cd "$PLUGIN_ROOT" && CR_FIRED_VIA=scheduled CR_RUNNER=cloud CR_DEVICE_WORKSPACE="<WORKSPACE_ABSOLUTE_PATH>" CR_WRITER_ID=<CR_WRITER_ID> CR_WRITER_DERIVATION=<CR_WRITER_DERIVATION> CR_STAGED_ROOT="<runtime root>"`

Below it is written **PREFIX**. `$PLUGIN_ROOT` is the folder the stub found; if a shell has lost it, find it again with the stub's own loop. `<runtime root>` is the `staged_root` Step 0's discovery printed, put in exactly as it came: the folder the runtime sits in on the computer. A fresh computer shell defines no variable for it, so every line the door renders for the computer must name it in full (cr1#2157).

**A `DEVICE_LINE`** is a line a container command printed for the computer: paste it into `mcp__remote-devices__device_bash` unchanged. A `DEVICE_REFUSED` instead of it means the door would not render it: before T5 that is the fallback; after T5, the error path.

**A fresh `<reads>`.** Every step after T4 that reads the page again first runs `PREFIX python3 shared/scripts/hub_update.py reads-dir` again, and saves that step's reads, and only those, under its new `reads`: that is `<reads>` for that step and its command. Never save into an earlier step's folder, where a document deleted since that read would still be read. Not `ok: true`: the error path (in the error path itself, set no light).

**Standing down.** Any answer with `stood_down: true` (this run's light is another run's now): send any `RESULTS` the device printed as ONE `batch`, paste its `DEVICE_LINE` (`finish none`), and reply with its `line`. STOP. Never write a light. A device answer carries no `DEVICE_LINE`: render its `finish none` with `PREFIX python3 shared/scripts/workspace_access.py plan script hub_update finish --json '{"arg": "none", "run_id": "<run id>"}'` and paste the ONE line it prints.

## Step 0 (T0 to T2): the tools and the folder

1. One ToolSearch loads the page's database tool (`ArtifactData`) and the device tools: `select:ArtifactData,mcp__remote-devices__device_bash,mcp__remote-devices__device_commit_files,mcp__remote-devices__get_device_info,mcp__remote-devices__device_request_folder_access`. A tool named only in the deferred list IS present: load it. If any of the five is not found at all: fallback.
2. Call `get_device_info`. When its `connectedFolders` does not hold `<WORKSPACE_ABSOLUTE_PATH>`, call `device_request_folder_access(paths=["<WORKSPACE_ABSOLUTE_PATH>"], reason="Command Room's <CHAT_DISPLAY_NAME> needs its workspace folder")` once. Refused, or no grant: fallback.
3. In the same turn, run this discovery on the computer: paste it into `device_bash` exactly as it stands. It prints ONE JSON line. Keep its `staged_root` as `<runtime root>`. Not one JSON line, `runtime_present` not `true`, or no `staged_root`: fallback (the whole bootloader stages the runtime).

```bash
<DISCOVER_BLOCK>
```

4. Then, in the container: `PREFIX python3 shared/scripts/hub_update.py reads-dir`. Its answer is one JSON line; keep its `reads` as `<reads>`: the folder every page read of this run is saved under, made in the container's temp folder, where `--reads` must be. Not `ok: true`: fallback.

## T3: the reads and `boot`, in one turn

Make these eight page reads on `<CR_PAGE>`, each with `out_dir` set to `<reads>`, and save each answer exactly as it came as its own file in that folder (a new name each, for example `answer-1.txt`). An empty collection answers one line: save that line too. A read the tool did not save into `<reads>` (an error, a refusal, an approval it could not get): fallback. Nothing has been written yet.

1. `list` on `status`
2. `list` on `feed`
3. `list` on `requests`
4. `query` on `choices`: `where: [["applied", "==", false]]`, `order_by` `created_at` ascending, `limit: 50`
5. `query` on `choices`: `where: [["by_page", "==", true], ["book_recorded", "==", false]]`, `order_by` `created_at` ascending, `limit: 50`
6. `query` on `choices`: `where: [["by_page", "==", true], ["book_recorded", "not-in", [true, "none"]]]`, `order_by` `created_at` ascending, `limit: 50`
7. `query` on `choices`: `where: [["applied", "==", true], ["created_at", "<", "<OLD_APPLIED_CUTOFF>"]]`, `limit: 50`
8. `query` on `choices`: `where: [["kind", "==", "job"], ["done", "==", true], ["created_at", "<", "<OLD_APPLIED_CUTOFF>"]]`, `limit: 50`

In the same turn, run `boot` on the computer: in the container, `PREFIX python3 shared/scripts/workspace_access.py plan script hub_update boot`, then paste the ONE line it prints into `device_bash`. That line names `<runtime root>` in full; a line that names `$RT` was rendered without it: fallback. The tool saves the long answer to a file; keep that file's path as `<boot file>`. A refused render, or a `boot` answer that is not one JSON line with `"verb":"boot"`: fallback.

## T4: `c1`

In the container: `PREFIX python3 shared/scripts/hub_update.py c1 --boot "<boot file>" --reads "<reads>" --page "<CR_PAGE>"`, with every saved answer's text on stdin in one heredoc. Its first line is one JSON answer:

- `fallback: true`: fallback.
- `stop: true`: send nothing to the page. Run its `DEVICE_LINE` (the `stop`), and reply with its `line` as the whole turn (when it has none, "The Hub's update did not start: <reason>."). STOP.
- Otherwise it printed `CLAIM`, any `LATER`, one `COMMIT` and a `DEVICE_LINE` (the device `claim`): go on.

## T5: the claim

Send `CLAIM`'s batch to the page as ONE `batch`, alone. Refused because `status/update` changed: another update holds the light; reply "Another update is running now; this one stopped without changing anything." and STOP. **From here on there is no fallback.**

## T6: in1 and the device `claim`

Send each `LATER` as ONE `batch` (a refusal there is left alone). Then `COMMIT`: call `device_commit_files` with its `from` file to its `to` path, and check its `sha` is what the tool reports. Then paste the `DEVICE_LINE` into `device_bash`. Its answer is one JSON line:

- `nothing: true`: nothing waits; go to TP.
- Otherwise it printed `WRITES`.

## T7: `WRITES`

Send `WRITES` as ONE `batch`. Refused because a document changed: make reads 4 to 6 again into a fresh `<reads>`, then `PREFIX python3 shared/scripts/hub_update.py c1 --reclaim --run-id <the run id c1 answered> --boot "<boot file>" --reads "<reads>" --page "<CR_PAGE>"` with the new answers on stdin; its `COMMIT` and `DEVICE_LINE` (`claim --again`) as at T6; send its `WRITES` once. Refused again: claim nothing; go to TP.

## T8 to T10: in2, the beat and the save

1. **T8, T9:** make reads 1, 4, 5 and 6 again into a fresh `<reads>`, then `PREFIX python3 shared/scripts/hub_update.py c2 --run-id <run id> --reads "<reads>"` with those answers on stdin.
2. **T10:** when it printed a `BEAT`, send it as ONE `batch` (refused: the light is another run's; reply "Another update is running now; this one stopped without changing anything." and STOP). `COMMIT` as at T6. Paste its `DEVICE_LINE` (`run`). Its answer prints `RESULTS` and one `next`:
   - `done`, or the rebuild already ran: go to TP.
   - `continue` or `build`: TR.
   - `detail`: TC.

## TR to TX: the slow calls, only at `next: continue` or `build`

1. **TR:** send `RESULTS` as ONE `batch`; `list` on `status` into a fresh `<reads>`.
2. **TS:** `PREFIX python3 shared/scripts/hub_update.py cbeat --slow --next <the device's next: continue or build> --run-id <run id> --reads "<reads>"`, with that read's answer on stdin. Send the slow mark's `BATCH`, when it printed one, as ONE `batch` (refused: the light is another run's; reply as at T10 and STOP).
3. **TX:** its `COMMIT` as at T6 (a fresh in2 for `continue`, a new in3 for `build`), then its `DEVICE_LINE` (`run --continue` or `build`). Its `next` decides again: `continue` or `build` back to TR, at most one slow call a turn; `detail` to TC; else TP.

## TC: the connector part, only at `next: detail`

From T10 or TX, never through TS (`cbeat --slow` takes only `continue` or `build`). First send any `RESULTS` not yet sent as ONE `batch`.

1. **TC1, the act.** Follow `skills/enable-command-room-schedules/references/cockpit-apply-detail.md` step 1 only, for the connector ids the `RESULTS` named, with this run's id. Never its steps 2, 3 or 4: the computer makes step 3's writes at TC5, and writes the light and the receipt itself. Save each choice's result as it came, one JSON object `{<choice id>: <its result>}`, as `results.json` in the new folder `PREFIX python3 shared/scripts/hub_update.py reads-dir` makes for it (its `reads`), where no page read is ever saved: that file is `<results file>`.
2. **TC2, the re-list, after TC1's last connector call.** `list` on `status`, and `query` on `choices`: `where: [["claimed_by", "==", "<run id>"], ["applied", "==", false]]`, `limit: 50`, into a fresh `<reads>`. These are this run's own claims, never read 4's window, so a press TC1 acted on is never left out and done again.
3. **TC3, `cbeat`.** `PREFIX python3 shared/scripts/hub_update.py cbeat --run-id <run id> --reads "<reads>" --results "<results file>"`, with TC2's answers on stdin. It prints `KEEP` (the results kept, and those `left` for the next run), any `BATCH` (the beat), one `COMMIT` and a `DEVICE_LINE` (`vet`). Answered `no_choices_read` or `reads_not_fresh`: TC2 again, then TC3, once; a second refusal goes to the error path.
4. **TC4, `vet`.** Send the beat's `BATCH` as ONE `batch` (refused: the light is another run's; reply as at T10 and STOP). `COMMIT` as at T6, then paste the `DEVICE_LINE` (`vet`) into `device_bash`. Not `ok: true`: the error path, and nothing is sent for step 3.
5. **TC5, step 3, only on vet's yes.** Its answer prints `STEP3` when a result was kept: step 3 of `cockpit-apply-detail.md`, made on the computer from the kept results, each write pinned to TC2's version. First save its writes, exactly as printed (the JSON after `STEP3`), as `step3.json` beside `<results file>`: that file is `<step3 file>`, which cland checks against vet's own plan (with no `STEP3`, there is none, and cland needs none). Send it as ONE `batch`, exactly as it came; never write a result by hand. One refused on a named document is sent again WITHOUT that entry, once per named entry.
6. **TC6, what landed, after TC5.** `list` on `status`, and `query` on `choices`: `where: [["claimed_by", "==", "<run id>"]]`, `limit: 50`, into a fresh `<reads>`, then `PREFIX python3 shared/scripts/hub_update.py cland --run-id <run id> --reads "<reads>" --vetted "<step3 file>"` with those answers on stdin. It prints `LANDED`, then either `RELAND` or one `COMMIT` and a `DEVICE_LINE` (`build`). `RELAND` writes once more each entry the page refused, pinned to this re-list. Send it as ONE `batch`, exactly as it came (an entry refused again is left as it is, never sent a third time), then make the same two reads into a fresh `<reads>` and run that `cland` line again; its second answer never prints `RELAND`. Then `COMMIT` as at T6. Answered `not_vetted`: nothing was written and this run's claims stay; vet's yes and its saved `STEP3` come first (TC4, TC5), then TC6 again.
7. **TC7, `build`.** Paste `cland`'s `DEVICE_LINE` (`build`) into `device_bash`: it counts only the results that landed. Its `next` decides as at TX.

## TP to TU: the rebuild's parts

Send any `RESULTS` not yet sent as ONE `batch`. For each part the device's answer names (`parts`), paste `PREFIX python3 shared/scripts/workspace_access.py plan script hub_update part --json '{"arg": <N>, "run_id": "<run id>"}'`'s line into `device_bash` (the part reads the run's rebuild token from the run's state, so it needs the run id); the tool saves each part's long answer to a file. Then `list` on `status` and `list` on `feed` into a fresh `<reads>`, and `PREFIX python3 shared/scripts/hub_update.py c3 --run-id <run id> --reads "<reads>" --token <the token the device named> --parts <N>` with the part files after it.

## TB: the batches

Send each `BATCH` `c3` printed as ONE `batch`, in order; the light comes last. One refused on a named document is sent again WITHOUT that entry, once per named entry. Never drop a pin to force a write.

## TF: the end

Paste `c3`'s `DEVICE_LINE` (`finish sent`, `finish notsent` or `finish none`) into `device_bash`, and reply with its `line`, word for word, as the whole turn.

## The error path

After T5, when a step fails (a refused batch this list does not name, a device answer with `ok: false` or a `next` that begins `fail`, a missing line):

1. End the run on the computer with its code (the `next`'s word after `fail`, else `stopped`): `PREFIX python3 shared/scripts/workspace_access.py plan script hub_update fail --json '{"arg": "<code>", "run_id": "<run id>"}'`, and paste the ONE line it prints into `device_bash`. It writes the receipt and prints the error `LIGHT`.
2. `list` on `status` into a fresh `<reads>`, then `PREFIX python3 shared/scripts/hub_update.py light-guard --run-id <run id> --reads "<reads>"`. Only when it answers `set_light: true`, send that `LIGHT` as ONE `batch`.
3. Reply with the device's `line`, word for word. Never invent a line.
