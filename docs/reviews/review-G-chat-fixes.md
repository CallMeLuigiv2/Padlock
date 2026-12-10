# Review G: the fixes to chat mode (2026-12-10)

Reviewer: independent, no stake in the result. I did not write this code.

What I read: `paddock/runner.py`, `chat.py`, `console.py`, `watchdog.py`, `gpulock.py`, `server.py`, `winjob.py`, `loop.py` (`protected_count`, `compact`), `backend.py` (`chat`, `unload`, `_SocketStopper`), `sandbox.py` (the Popen calls, the reaper), `cli.py`, `evals.py` (the two lines review E named), `tests/test_chat.py`, `docs/DESIGN.md` section 7, `README.md` "### Chat", `docs/THREAT-MODEL.md` "Chat mode", `docs/LAB-NOTEBOOK.md` around line 1071, review E, and the probe and its log.

What I ran (nothing that touches a model, Docker, Ollama, WSL, the GPU or the lock):
- `python -m pytest tests -q -p no:asyncio` once: all 203 pass.
- Scratch scripts in `C:\Users\Owner\AppData\Local\Temp\claude\s\090523738573\scratchpad\review-g\`: `fuzz_compact.py` (4,000 random chat histories through `compact_chat`), `demo1.py` to `demo6.py` (command parsing, key reader, pipe console, big messages, watchdog race, `GpuLock` reuse), `scen.py` (six runner scenarios with the fakes from `tests/test_chat.py`), `mutate.py` (20 mutations, run on a COPY in `review-g\mut\`, `tests/test_chat.py` only).
- I wrote no file under the project except this report. I created no `STOP` file.

Tags: **RAN** = I saw it happen. **READ** = I traced it in the code and infer it. **UNVERIFIED** = needs a real console, Ollama, WSL or Docker, which I may not use now.

## 0. Summary

0 critical, 0 high, 4 medium, 11 low new findings. Of review E's 20 findings: 12 fixed, 6 partly fixed, 2 not fixed (finding 6, Ctrl+C, the planned change; finding 19, left out on purpose and documented). One of the 12 (finding 14) creates a new problem when `own_server = false` (N2).

I found no way for a chat session to skip the runner's tear-down, and none that runs it twice. I ran six awkward sequences (failed reload, Ctrl+C inside the reload's lock call, an exception in the idle unload, an unconfirmed unload followed by `/exit`, and more) and each one ended in export, destroy, server stop and lock release.

The weak spots are different: a conversation that can be wedged without any bug in the model (N1), a config where the harness loses track of the model (N2), a second Ctrl+C that destroys the patch (N3), and a document that promises something the code does not do (N4).

## 1. The 20 findings of review E

| # | Finding (short) | Status | Evidence |
|---|---|---|---|
| 1 | Idle session kept the GPU lock and said "free" | **fixed** | `runner.py:357-379` unloads, looks at VRAM, then releases the lock and clears `dog.lock_held` first. RAN `scen.py` case d: log is `unload, gpu.check, lock.release`. Mutations M9, M10, M16 are killed by tests. Caveats in N8. |
| 2 | Compaction kept request 1 for ever, answers without questions | **fixed** | `chat.py:131-209` deletes whole exchanges. RAN `fuzz_compact.py`: 4,000 random histories (1-6 exchanges, 1-3 calls per step, notes, answers), 0 orphan tool results, 0 answers after the wrong question, current request always kept. But see N1 (a case it cannot handle). |
| 3 | Reload checked less than a start | **fixed** | `runner.py:394-408`: takes the lock, runs `refuse_if_gpu_in_use`, `refuse_if_gpu_memory_taken`, `refuse_if_memory_short`, refreshes `vram_baseline`. Mutation M15 (drop the GPU-memory check) is killed. Mutation M2 (keep the old baseline) SURVIVES (section 3). |
| 4 | Pipe input: alarm not seen while waiting; `/diff` and unload not alarm-aware | **partly** | Waiting is fixed: `console.py:306-355` reads in a thread and polls `abort` every 0.1 s. RAN: an open silent pipe returned `None` 0.55 s after `abort.set()`. `/diff` (up to 300 s) and the idle unload (up to 90 s) still ignore alarms; `DESIGN.md` 7.10 now says so. |
| 5 | Backslash + Enter removed a backslash | **fixed** | `console.py:243-267`. RAN: pasted `pip install \` + Enter keeps the backslash (test); typed `C:\temp\` + Enter + Enter gives `C:\temp\`. Cost: one extra Enter. |
| 6 | Ctrl+C reaches the server and the lock helper | **not fixed** | `gpulock.py:52` and `server.py:64` have no `creationflags`; only the reaper has them (`sandbox.py:211-213`). The probe log shows the helper dying and the lock being free after Ctrl+C with today's flags. HELP (`chat.py:91`) and the README still advertise Ctrl+C as the normal way to leave. Section 5 and N3. |
| 7 | 12-hour box ends without a warning | **partly** | Keyboard console: fixed. `chat.py:595-634` ends the session `max_wall_s + 600` s before the box; the "can stay open until HH:MM" line is printed; mutation M13 is killed. Not fixed for pipe input (N5), the `over.set()` line at `chat.py:601` is untested (M3 survives), and a config with `max_wall_s` of about 11.8 h or more ends the chat at once (N12). |
| 8 | Characters above U+FFFF dropped | **fixed** | `console.py:186-190`. RAN: `"\ud83d","\ude00"` gives `x` + the emoji. |
| 9 | `à` taken for an arrow-key prefix | **partly** | `console.py:97-124` asks the console (`PeekConsoleInputW`). I checked the struct layout: INPUT_RECORD is 20 bytes, KEY_EVENT_RECORD 16, offsets right. I could not test it on a console. The fallback when the peek gives no answer still swallows the next key (N6). |
| 10 | `/work/app.py fails` taken for a command | **partly** | `chat.py:441-450`. Paths with a second slash or a dot are messages. RAN: `/tmp has what in it?` and `/work is empty, why?` still answer "There is no command". N7. |
| 11 | Esc inside pasted text clears the message | **fixed** | `console.py:274-276`. RAN: `ab`, Esc, `cd` gives `abcd`. Mutation M17 is killed. |
| 12 | Failed unload reported as done; reload refuses on the model's own memory | **fixed** | `runner.py:368-379` believes the VRAM reading, not the server's word; `runner.py:389-393` skips the checks when the model is still there under our lock. Edge case in N8. |
| 13 | Key watcher dies silently | **fixed** | `chat.py:681-699` keeps polling `abort` when the keyboard cannot be read. Mutation M8 is killed by `test_an_alarm_still_cuts_a_running_command_when_the_keyboard_cannot_be_read`. |
| 14 | `keep_alive = 24h` replaced the person's value | **fixed for the default, worse when `own_server = false`** | `chat.py:776-781` leaves it alone for a tray Ollama. That removes the 24 h hazard and creates N2. No test covers it (M5 survives). |
| 15 | Later calls of a lost-box turn have no result | **fixed** | `chat.py:402-403` and `392-394`. |
| 16 | One huge message wedges the conversation | **partly** | `chat.py:249-257`, `635-640` turn away a message over half the window. RAN (N1): two messages of 49 % each wedge it the same way. |
| 17 | Esc kills every process in the box | **fixed (said)** | HELP line 89, `DESIGN.md` 7.10, README. |
| 18 | CRLF paste doubles line breaks | **fixed** | `console.py:243-249`. RAN: `a\r\nb\r\n` gives `a\n  | b\n` (one break per line). |
| 19 | No per-message backstop in the watchdog | **not fixed, said** | `runner.py:355` still sets `deadline = None`. The watcher thread (`chat.py:683`) cuts a reply or command one second after `max_wall_s`; the main-thread steps (export, unload) have only their own limits. `DESIGN.md` 7.4 and 7.10 say this plainly. |
| 20 | Documents wrong | **partly** | (a) `THREAT-MODEL.md` now has a chat section; `docs/PROGRESS.md` still never mentions chat (RAN grep: no match). (b) `DESIGN.md` 7.8 now describes `_raw` correctly. (c) `ENDINGS["interrupted"]` now says a half-written answer is not kept (`chat.py:96`). (d) `evals.py:114` still says "13,563 MB free, 19,275 seconds later". (e) `evals.py:117` still waits without printing anything. |

## 2. New findings, most severe first

### Medium

**N1. MEDIUM, RAN: two messages just under the 50 % limit wedge the conversation until `/clear`.**
`chat.py:257` (`MESSAGE_SHARE`), `chat.py:179-187` (stage 3 refuses to delete an exchange whose last message is inside the protected tail), `loop.py:77-98` (`protected_count`).
Sequence (`demo4.py`, a fake server that reports honest token counts): message A is 56,199 characters (49 % of the 32,768-token window), the model answers; message B is 56,199 characters. B ends `context_full` with one backend call in total. Then `short question?` and `another short one` also end `context_full`, with no model call at all. The history keeps growing (3, 4, 5, 6 messages).
Why: at the first step of a message, `protected_count` keeps the previous answer (the last assistant message) as "recent". Exchange 1 ends with that answer, so `starts[1] > len(messages) - keep`, and stage 3 breaks out. Nothing else can remove REQ A. This is review E's finding 16 again, at 98 % instead of 400 %. `DESIGN.md` 7.3 says the first huge message problem is solved; it is solved for one message only.
Smallest fix: in `compact_chat`, compute the protected tail for the current exchange only (never let it reach back past the current request) so the previous whole exchange can go; or make `too_long` compare the message plus what is already in the history (after a dry-run compaction) against the window. A test needs two big messages in a row.

**N2. MEDIUM, RAN (the config value) and READ (the effect): with `own_server = false` the model can leave the server while the harness believes it is loaded, and the next message loads it with none of the guards.**
`chat.py:776-781`, `runner.py:355` (nothing re-checks), `chat.py:583` (`loaded = True`).
RAN `demo5.py`: `chat_main` with `own_server = true` sends `keep_alive 24h`; with `own_server = false` it sends the default `10m`, and the idle unload is still 20 minutes. Between 10 and 20 minutes of quiet, Ollama drops the model by itself. The harness still holds the lock and says `loaded`. The next message goes straight to `backend.chat`, which makes Ollama load a 31 GB model inside an ordinary request: no `refuse_if_memory_short`, no 0.25 s watchdog, no VRAM look. That is exactly the load the project's memory rule exists to guard (THREAT-MODEL "Memory"). Same effect with `--idle-minutes 0` after 10 quiet minutes.
Smallest fix: when `own_server` is false, send `keep_alive` of idle time + 5 minutes (and a large value for `--idle-minutes 0`), or ask `backend.loaded()` before each message and run the reload path if the model is gone. Add a test with `own_server = false`.

**N3. MEDIUM, READ (mechanism confirmed by the probe): a second Ctrl+C during the tear-down kills the `docker exec` that saves `changes.patch`, and in chat the tear-down is silent, so people will press it.**
`runner.py:10-11` (docstring: each step survives a second Ctrl+C), `runner.py:442-450` (`step` catches `KeyboardInterrupt`), `sandbox.py:82` and `sandbox.py:351` (`docker` is started without `creationflags`), `chat.py:666` (the "ending the session ..." line is printed only on the paths that return from `converse`, not on Ctrl+C).
Sequence: Ctrl+C at `you>`. `KeyboardInterrupt` goes to `run_task`, which prints nothing during the tear-down. Export, destroy, server stop and the 30 s GPU wait can take tens of seconds, up to minutes with a big workspace. The person presses Ctrl+C again. Python survives it (`step`), but `docker.exe` is attached to the same console and receives the same event, so the export ends without the archive. The box is destroyed right after. The work is gone; `teardown_problems` says `save changes: KeyboardInterrupt` afterwards. The reaper survives because it has the flags (`sandbox.py:211-213`); the export does not.
Not run: I may not start Docker. The probe shows the same mechanism for `wsl.exe` (a console program with default flags).
Smallest fix: (1) print one line when the tear-down starts, whatever the reason; (2) start the `docker` calls in `_run_bounded` and the exporter with `CREATE_NEW_PROCESS_GROUP` (the harness already kills them explicitly on timeout, `sandbox.py:125-132`).

**N4. MEDIUM, READ: `docs/LAB-NOTEBOOK.md:1071` says "Chat mode turns the prompt cache off for its own server (`LLAMA_ARG_CACHE_RAM=0`)". No code does.**
`grep CACHE_RAM`: only `configs/no-prompt-cache.toml:12`. `chat_main` changes only `keep_alive` and `think` (`chat.py:776-784`); `runner.py:268` passes `cfg.model.server_env` unchanged. The notebook describes a run that ended 511 MB over the watchdog's limit because of the cache, and says a chat is the case where that happens (every `/clear` and every compaction). The notebook file is newer than `chat.py` (01:42 against 01:35), so this may be a change that has not been made yet. As it stands, a long chat runs with the cache on.
Smallest fix: set `server_env["LLAMA_ARG_CACHE_RAM"] = "0"` in `chat_main` (and test it), or correct the notebook.

### Low

**N5. LOW, RAN: with a pipe or file as input, the session never ends at the box's end and never idles.** `console.py:329-352` never calls `idle`, so `over.set()` (`chat.py:601`) is never reached. `demo3.py`: with `box_ends_at` already in the past, the session was still waiting 2 s later and ended only when a line arrived. A pipe that stays open (a driver script) can outlive the 12-hour box; the workspace is then lost, which is review E's finding 7. Fix: have `LineConsole` call `idle(seconds)` from its 0.1 s polling loop.

**N6. LOW, RAN: if the console peek cannot say what `0xE0` was, the next key is swallowed.** `console.py:177-185`. `demo3.py`: keys `c a f à Enter` with no answer from the peek gives no message (Enter was taken as the "second code"). The comment says a lone `à` must never wait for a key; the code instead drops the letter and the Enter. When the peek is `None` is uncommon (stdin is not a console buffer, or only modifier records wait). UNVERIFIED and suspected: a dead-key `à` (US-International layout, backtick then `a`) may show the dead-key record first, so the peek says "not text". Fix: with `is_text is None` and a key waiting, treat `0xE0` as a letter unless the waiting code is a known scan code.

**N7. LOW, RAN: `command_of` still refuses messages that start with a one-word path.** `chat.py:441-450`. `/tmp has what in it?`, `/work is empty, why?`, `/fix the typo` all give "There is no command". `/help me` runs `/help` and drops `me`; `/exit, I am done` is "no command". README and `DESIGN.md` 7.9 promise that a line starting with a path goes to the model and that only five commands exist (there are seven names). Fix: treat only an exact known command, or a known command followed by a space, as a command; send everything else to the model.

**N8. LOW, READ: an idle unload that fails is final, and `unload()` never asks the server.** `chat.py:603` (`not loaded` returns False for ever), `runner.py:368-379`. If the GPU did not look empty within 30 s, the lock stays until the session ends even if the card empties a minute later; `/status` (`chat.py:733`) says "unloaded (idle)" when the unload failed. In the other direction, `unload()` releases the lock when VRAM is `<= baseline + 500`; if the baseline was high (a game running at the start, closed since) a model that did not unload could pass this test. Fix: retry the hand-back every few minutes; also require `backend.loaded()` to be empty before releasing.

**N9. LOW, READ: an alarm unrelated to the harness ends an idle session.** While the model is unloaded the watchdog still runs its memory checks (`runner.py:355`, `watchdog.py:173-181`). Free RAM below the limit twice in a row (a browser, a Windows update) ends the session, with exit code 1, hours after the person left. Changes are saved, so it is a nuisance rather than a loss. Not documented in section 7.7. Fix: ignore (log only) the RAM and commit alarms while the model is unloaded.

**N10. LOW, RAN: an exception in the idle unload or in the reload ends the whole session.** `chat.py:607` has no `try`; `reload` lets `OSError` pass (for example `wsl.exe` not starting, `gpulock.py:52`). `scen.py` case c: an `OSError` from the GPU look during the unload gives `harness_error: OSError` and the session is over (tear-down is clean). Fix: catch `Exception` around `s.unload()` in `idle`, and `OSError` around `s.reload()` in `converse`, and say so on screen.

**N11. LOW, RAN: the watchdog reads `lock_held` twice.** `watchdog.py:170`: `if self.lock_held is not None and not self.lock_held()`. `unload()` sets `dog.lock_held = None` from the main thread (`runner.py:376`). `demo2.py` forces the interleaving: `TypeError: 'NoneType' object is not callable`. The watchdog's `run` catches it and counts one blind look (`watchdog.py:211-217`), so it is harmless today, but five unlucky looks in a row would raise a false alarm. Fix: `held = self.lock_held` once.

**N12. LOW, READ: `max_wall_s + 600 >= box lifetime` ends the chat before the first message.** `chat.py:588-596`. With `max_wall_s` near 11.8 h the "can stay open until" time is in the past, `time_is_up()` is true at once, and the exit code is 0. No config check. Fix: refuse such a config in `chat_main`.

**N13. LOW, READ: a normal Ctrl+C exit is recorded as an alarm and exit code 1, though HELP says it "ends the session, as /exit does".** `chat.py:91`, `runner.py:425-428`, `chat.py:809`. Result reason is `aborted: Ctrl+C`; the summary has no `chat session, N messages`; the probe shows the lock helper dying first, so the watchdog also logs "the GPU lock was lost" in `watchdog_alarm`. Documents and the exit code disagree; a script cannot tell Ctrl+C from a crash.

**N14. LOW, READ: a failed call is relabelled "the person interrupted this command" whenever `stop` is set.** `chat.py:405-408`. An unknown tool or a bad argument that fails in the same instant as Esc gets the wrong text, and the model is told the person stopped it. Rare. Fix: relabel only a result whose error text is the box's "the run is being ended" line.

**N15. LOW, UNVERIFIED: the tear-down after an idle unload still calls `backend.unload()` with the lock released.** `runner.py:465-466`. If a server version loads a model in order to unload it (an `/api/generate` with `keep_alive: 0` and no prompt on a model that is not loaded), that load would happen without the lock. I believe current Ollama just answers "unload" without loading, but I may not call Ollama, so I did not check. Fix if in doubt: skip the unload when `gpu_touched` is false and the server is ours (it is stopped next anyway).

## 3. Test quality (`tests/test_chat.py`)

I applied 20 one-line mutations to a copy and ran `tests/test_chat.py` against each. 14 were killed. 6 survived:

| Mutation | Result | What is missing |
|---|---|---|
| M1 reload no longer re-arms `dog.lock_held` | SURVIVES | No test that a lost lock after a reload raises the alarm. `chat_life.Lock.held()` is a flag, so it cannot be lost. `test_an_idle_chat_hands_the_gpu_lock_back...` only checks that a given-back lock raises no alarm. |
| M2 reload keeps the old VRAM baseline | SURVIVES | `wait_for_gpu_to_empty` is replaced by a lambda that ignores its argument (`chat_life`, line 889), so no test can see which baseline is used. |
| M3 `over.set()` never called at the box's end | SURVIVES | `test_the_session_ends_in_order_before_its_sandbox_does` only checks the case where a message arrives after the time is up. Nothing tests a session that sits at an empty prompt when the box's end comes. With the real `KeyConsole` that is the ONLY way out (and N5 shows the pipe console has none). |
| M5 `keep_alive = 24h` also with `own_server = false` | SURVIVES | No test of `chat_main` with `own_server = false` (N2). |
| M6 exit code ignores tear-down problems | SURVIVES | `test_chat_main_says_how_the_session_ended_with_its_exit_code` covers only exit codes 1 (Ctrl+C) and 2. |
| M7 `session_time_limit` exit code becomes 1 | SURVIVES | No test of the exit code after the session's own time limit. |

Other points:
- `test_a_message_too_big_for_the_window_is_turned_away` (`:758`) tests one 400,000-character message. It cannot see N1 (two messages under the limit). `MockBackend` reports `prompt_tokens = 1000` whatever it was sent, so the context estimate stays near 3 % in almost every chat test; a test needs a backend that counts honestly, as my `demo4.py` does.
- `test_compaction_removes_whole_old_exchanges...` (`:235`) builds histories with one call per step and no notes. My fuzz with 1-3 calls per step, notes and answers found no fault, so the property holds, but the test would not have shown it.
- `test_the_letter_a_grave_is_not_taken_for_an_arrow_key` (`:448`) tests the fake `next_is_text`. The real `_console_next_is_text` (`console.py:97-124`) has no unit test, not even for the struct size. The default `FakeKeys` has no `next_is_text`, so `test_backspace_escape_and_keys_that_are_not_text` (`:417`) pins the behaviour that N6 complains about (`\xe0` then any waiting key vanishes).
- `test_ctrl_c_seen_by_the_key_watcher_reaches_the_main_thread` (`:726`) and the first half of `test_escape_while_the_model_works` raise `KeyboardInterrupt` from the `escape_pressed` fake. Whether a real `getwch` returns `\x03` while the main thread polls with `kbhit` is not shown by them. (The author reports a real-console check of Ctrl+C as a character; I could not repeat it.)
- `chat_life`'s fake `Lock` never models the helper process. Nothing tests the real `GpuLock` across release and acquire. I ran `demo6.py`: a fake process, three acquire/release cycles and a double release behave. That is the only evidence that reload's re-acquire of the real object works.
- Colour: `_Screen` is only ever built on a `StringIO`, so the colour path (`console.py:142-149`, the `RESET` around newlines) is never run in a test.
- Tests that cannot fail: none found among the new ones. `test_the_command_line_has_chat` replaces `chat_main` and checks the argument parsing only (as review E said).

## 4. Statements in the documents that the code contradicts or nothing supports

1. `README.md` Chat, `DESIGN.md` 7.9: "A line that starts with a path ... goes to the model." Only paths with a second slash or a dot do (N7). `/tmp ...` and `/work ...` do not.
2. `DESIGN.md` 7.9: "a command only if it is one of the five". The code has seven names (`/help /status /diff /clear /exit /quit /q`), and `/help me` runs `/help`.
3. HELP (`chat.py:91`): "Ctrl+C end the session, as /exit does". It ends with reason `aborted: Ctrl+C`, exit code 1 and no `chat session, N messages` summary (N13).
4. `DESIGN.md` 7.5 says Ctrl+C reaches the model server and the lock helper and "would take the session's legs away", and 7.5 and the README then make Ctrl+C the way to end the session. The text does not say what happens in the minutes after the helper is dead (finding 6).
5. `runner.py:10-11`: "each step survives ... a second Ctrl+C". True for Python; not for the `docker` children (N3).
6. `DESIGN.md` 7.7 and `THREAT-MODEL.md`: "every check a start makes". A start also checks disk space, Docker, the image and the STOP file (`runner.py:142-156`); the reload does not.
7. `THREAT-MODEL.md` ("14 checks, all as expected") and `DESIGN.md` 7.6 ("24 checks on a real Windows console"): two different numbers for the same test. I cannot tell which is right.
8. `docs/LAB-NOTEBOOK.md:1071`: "Chat mode turns the prompt cache off for its own server". Not in the code (N4).
9. `DESIGN.md` 7.7 / 7.10 do not say that an idle session can be ended by a memory alarm that has nothing to do with the harness (N9), or that a failed hand-back is never retried (N8).
10. `DESIGN.md` 7.4: "What bounds a session is its box". Not true for pipe input (N5).
11. `DESIGN.md` 7.5: "the server stops generating when the connection closes". Not supported by anything here; I could not call Ollama.
12. `docs/PROGRESS.md` has no word about chat mode. `evals.py:114` comment is still nonsense ("19,275 seconds").
13. `DESIGN.md` 7.3: "The first huge message problem is solved." Two messages under the limit still wedge the chat (N1).

## 5. The planned change to `gpulock.py`

Files: `locktest\probe.py` and `probe.log` (in the scratchpad `locktest` folder).

**Does the evidence support the change? Yes, for the lock helper.** The log shows, for the unchanged flags (twice, first and last arm): after a console Ctrl+C `held()` is False and a second WSL process can take the lock at once (`free for others=True`). With `CREATE_NEW_PROCESS_GROUP`, with `CREATE_NO_WINDOW`, and with both, the helper survived (`held()=True`, `free for others=False`) and `release()` took 0.00-0.02 s. In every arm the probe process itself saw the Ctrl+C (`this process saw it=True`), so the event was delivered and the helper's survival is not an artefact.

**Is the probe measuring what it claims? Mostly yes.** Good points: it runs the real `GpuLock.acquire`, not a copy (the Popen is wrapped, `gpulock.py` is untouched); it uses a test lock file, not `/tmp/gpu.lock`; "free for others" is asked of the kernel by a separate `flock -n` in a separate console, so it measures the lock itself and not just `proc.poll()`; the arms are in an ABBA order, which shows that the first arm did not poison the later ones. Weak points:
- `GenerateConsoleCtrlEvent(0, 0)` is the right event for Ctrl+C. It is not Ctrl+Break and not a console-window close. A new process group only disables Ctrl+C; a Ctrl+Break key still reaches every attached program. `CREATE_NO_WINDOW` (a console of its own) covers both, and `NO_WINDOW` alone survived. The reaper (`sandbox.py:205-215`) uses both flags and says why; I would copy that.
- Two runs of the "as it is now" arm, one run of each other arm, 3 seconds each. The mechanism is deterministic, so this is enough for Ctrl+C; it is thin for timing claims.
- It ran in a classic hidden console. Windows Terminal puts a pseudo-console in between; I expect the same result, but it was not tested.
- It did not test the case the flags must not break: a hard kill of the harness. Today the kill-on-close job (`gpulock.py:57`, `winjob.py`) ends the helper. With a console of its own it should still, because the job does not depend on the console, but nothing shows it.
- It says nothing about `ollama serve`, so it cannot tell how bad the window is (finding 6): if the server also dies on the first Ctrl+C, the model leaves the GPU within seconds, and the hole is a few seconds wide. If it survives, the lock is gone for the whole tear-down (up to minutes).

**Does anything else on the console have the same problem? Yes.**
- `ollama serve` (`server.py:64`) and the model runner it starts. Go programs treat the console Ctrl+C as an interrupt and normally shut down; I expect it dies. UNVERIFIED; the probe can test it with no model: start `ollama serve` on a spare port in the same hidden console. Rules forbid me from doing it now.
- `docker exec` and `docker rm` (`sandbox.py:82`, `sandbox.py:351`): N3. These are the ones that matter most, because they carry the patch.
- `nvidia-smi` (`watchdog.py:71`, `subprocess.run`): killed by Ctrl+C. The GPU look in the tear-down then returns nothing and `teardown_problems` says "could not see whether the GPU memory came back".
- The reaper is already safe.

**Warning about one interaction.** Today, when the server dies at the same moment as Ctrl+C, a blocked read in `backend.chat` returns and Python can raise `KeyboardInterrupt`. On Windows a Python socket read is generally not interrupted by Ctrl+C until it returns (my knowledge of CPython, not run here). If the server is given the flags too, Ctrl+C during a first-byte wait (`first_byte_timeout_s` is 600 s, `stall_timeout_s` 180 s) may seem dead for as long as the server is silent. Esc works through `_SocketStopper`; Ctrl+C would not. In `run` mode there is no Esc. Test this before giving the server the flags.

**What I would want tested before trusting the change:**
1. The probe, repeated with the real change in `gpulock.py`, plus an arm that sends `CTRL_BREAK_EVENT` and an arm that closes the console.
2. Hard kill: start a hidden-console process that takes the lock with the new flags, `taskkill /F` it, and check the lock is free within a few seconds and no `wsl.exe` remains.
3. The same probe with `ollama serve` (no model) on a spare port, with and without flags: does it exit on Ctrl+C, how fast, does it leave a runner behind?
4. After the benchmark is finished: one real chat in a hidden console with a short scripted model, Ctrl+C at `you>`, and a check that the lock stays held until the last tear-down line. Then the same with a Ctrl+C during a model turn (the recv question above).
5. A unit test that `GpuLock.acquire` passes the flags, so that nobody removes them. Weak, but it pins the decision.

## 6. What I did not look at

- Anything that needs a real console, Ollama, WSL or Docker. In particular `PeekConsoleInputW` and `getwch` on this Windows version; the author's own real-console runs; whether `ollama serve` exits on Ctrl+C; what `keep_alive: 0` does to a model that is not loaded; whether an Esc closes the stream and stops generation.
- `time.monotonic()` against a PC that sleeps or hibernates: `box_ends_at` uses it, the box's `sleep` counts wall time. Not examined.
- Paste timing: the 30 ms gap that separates a typed Enter from a pasted one (`console.py:38`). Windows Terminal may deliver a large paste in slower chunks; the fakes cannot show it.
- `bench/*`, `escape_tests.py`, `evalcheck.py`, the `transcript.py` rendering of the `user` event, `config.py` beyond the fields named, and `docs/LAB-NOTEBOOK.md` beyond the passage about the cache.
- The statistics in `DESIGN.md` 7.7 ("about 20 seconds", "10 GB RAM", "22 GB commit").
- I ran the whole test suite once. The three scratch programs that call `chat_life` and `Lifecycle` used the test helpers as they are.
