# Review H: the fixes after review G (2026-12-10)

Reviewer: independent, no stake in the result. I did not write this code.

What I read: review G first, then `paddock/runner.py`, `chat.py`, `console.py`, `winjob.py`, `gpulock.py`, `sandbox.py`, `watchdog.py`, `server.py`, `config.py`, `evals.py` (the lines review E named), `backend.py` (`loaded`, `unload`, `_json`), `cli.py`, `loop.py` (`protected_count` use), `tests/conftest.py`, `tests/test_review_g.py`, the helpers in `tests/test_chat.py` and `tests/test_review.py`, `docs/DESIGN.md` section 7 (and 4.7), `README.md` "### Chat", `docs/THREAT-MODEL.md` ("Memory" and "Chat mode"), and `docs/LAB-NOTEBOOK.md` E12, E13, E14, "Where the settings ended up", "Not run".

What I ran (nothing that loads a model, starts a model server or touches the desktop):
- `python -m pytest tests -q -p no:asyncio` in the project, three times. The first run (about 02:17) gave `1 failed, 217 passed`: the failing test was `test_ctrl_c_is_ignored_while_the_tear_down_runs_and_works_again_after_it`. The author changed `runner.py` (02:15) and `test_review_g.py` (02:16) while I was reading, and replaced that test. The later runs give `219 passed`. Everything below is about the files as they stood at 02:16 (no project file changed after that while I worked; I checked by diffing against my copy).
- `python -m paddock doctor` once. All rows `ok`. This ran the REAL lock helper (`wsl.exe` started with `OWN_CONSOLE`), the real `nvidia-smi` and the real `docker` calls with the new flags, and the lock was taken and released.
- My own scripts, all in `C:\Users\Owner\AppData\Local\Temp\claude\s\090523738573\scratchpad\review-h\`:
  - `mutate.py` (57 one-line mutations, one at a time, each followed by the whole suite, on a COPY in that folder; log in `mutate.log` and `mutate2.log`).
  - `probes\test_probe_h.py`, `probes\test_probe2_h.py` (pytest files that import the project's code and the project's own fakes: a fake GPU world, a fake lock, a fake model server; they run `run_task`, `chat_main` and `ChatFront` end to end).
  - `fuzz_compact.py` (review G's fuzz, run on the new `compact_chat`: 4,000 random chat histories).
  - `real_flags.py` (real `docker version`, real `nvidia-smi`, real child processes through `_run_bounded` with the new flags).
- I wrote no file in the project except this report. I created no `STOP` file. Nothing was sent to the desktop.

Tags: **CONFIRMED-RUN** = I saw it happen. **CONFIRMED-READ** = I traced it in the code. **SUSPECTED** = needs a real console, Ollama, WSL or the model.

## 0. Summary

0 critical, 0 high, 1 medium, 9 low new findings (F1 to F10).

Of review G's 15 findings: 12 fixed, 2 partly fixed (N8, N13), 1 not fixed but now documented (N9). Of its 6 surviving mutations: all 6 are killed now (one of them only by a hang, not by a failing assertion). Of its 13 document mismatches: all 13 are fixed in the text. Section 4 lists what is newly wrong or still off.

I found no order of events in which the lock is free while the model is on the GPU. I tried: normal idle and reload, a reload refused for memory, a reload refused because the lock is busy, Ctrl+C inside the reload's model load, Ctrl+C at the prompt, an idle unload that is never confirmed. In every case the fake world's invariant "model on GPU implies lock held" held at every step, and the watchdog raised no alarm. I found no tear-down step without a time limit. The worst case is long, though (F3).

The one medium finding: a config with a model name without a tag (`model = "qwen3"`) makes every chat message refuse, because the new "is the model still there?" question compares names exactly and Ollama reports `qwen3:latest` (F1).

57 mutations: 41 killed by a failing test, 4 killed only because the test run hung (400 s time-out), 12 survived (section 3).

## 1. New findings, most severe first

### Medium

**F1. MEDIUM, CONFIRMED-RUN (with a fake server that answers as Ollama does): a model name without a tag blocks every chat message.**
`runner.py:430-436` (`model_loaded`, exact `==` on `m.get("name")`), `runner.py:446-449` (`reload`, same), `chat.py:674`, `runner.py:102-112` (`refuse_if_gpu_in_use`).
Scenario: the config says `model = "qwen3"`. `ollama ps` and `/api/ps` report `qwen3:latest`. Before every message, `model_loaded()` says "no". `reload()` then also says "not there", skips the lock step (the lock is held), and runs `refuse_if_gpu_in_use`, which sees a loaded model in an own-server session and refuses: "a model is already loaded in your Ollama: ['qwen3:latest']. Not touching it." The message is not sent, and the same thing happens on every later message. The chat is unusable. `run` works with the same config, so it is confusing. My probe `test_probe_bare_model_name` printed exactly this for two messages. The default model and every shipped config carry a tag (`:mix-31g`), so the owner's PC is not affected today. This is new: before the "ask before every message" change, only the idle-reload path compared names.
Fix: one helper that compares the way Ollama names models (add `:latest` when there is no tag, compare both `name` and `model` fields), used in `model_loaded`, `reload` and `refuse_if_gpu_in_use`. Test with a fake that returns `qwen3:latest` for `qwen3`.

### Low

**F2. LOW, CONFIRMED-RUN: a second Ctrl+C that lands in the line printed after the first one makes `chat_main` end with a traceback, after a complete tear-down.**
`runner.py:484-491` (the `except KeyboardInterrupt` block prints and logs BEFORE the hold), `runner.py:510` (the hold is installed only at the top of `finally`).
Scenario: the person presses Ctrl+C, sees nothing for a moment, presses it again. If the second press arrives while `say(...)` or `fail(...)` is running, `KeyboardInterrupt` leaves the `except` block. `finally` still runs the whole tear-down (my probe: export, box destroy, server stop, summary written, `teardown_problems` empty), and then the exception goes out of `run_task` and `chat_main`. The person sees a Python traceback instead of "ended: ..." and the clean-up report, and the exit code is not 0/1/2. I injected the second press by making `print` raise on that line. A press in the few microseconds before the first line of `finally` would skip the tear-down completely (CONFIRMED-READ; the window is tiny; the box reaper and the job object would still clean up, but the patch would be lost).
Fix: call `_hold_ctrl_c()` as the first statement of the `except KeyboardInterrupt` block too (and have `finally` reuse it), or install the hold before the `try` ends.

**F3. LOW, CONFIRMED-READ: the tear-down cannot be stopped by the person, and its worst case is about 11 minutes. The screen says "a minute".**
`runner.py:488-491` (message), `runner.py:510-571` (steps), limits at `sandbox.py:222` (20 s), `sandbox.py:280-283` (20 s + 30 s), `sandbox.py:338-401` (300 s + 60 s), `sandbox.py:63` (60 s diff), `sandbox.py:229` (60 s), `server.py:97` (30 s), `watchdog.py:243-245` (15 s + 15 s), `runner.py:236-254` (30 s + one 10 s `nvidia-smi`), `gpulock.py:102` (10 s).
Every step has a limit of its own, so nothing can hang for ever (this was the question). Adding the worst cases of the steps that run after an interrupt gives about 680 s. I did not make any step reach its limit. In that time Ctrl+C does nothing (it is only noted: `runner.py:258-271`), and the person is told neither how long it can take nor that closing the window ends it at once (and loses the patch). A second press gives no sign that it was seen.
Fix: print one line per tear-down step as it starts ("saving the changes ...", "destroying the box ...") and make the first message say "up to about 10 minutes; closing the window ends it at once but loses the changes". Echo a second press ("still saving; this is not stuck").

**F4. LOW, CONFIRMED-RUN: Ctrl+C while the model is still loading gives exit code 0.**
`chat.py:858` (`"aborted: Ctrl+C"` counts as "ended as asked"), `chat.py:802` (docstring: 2 means "it never started").
Scenario (probe `test_ctrl_c_while_loading`): a `KeyboardInterrupt` during `backend.load`. Output: `ended: aborted: Ctrl+C   turns=0`, exit code 0. No session ever began. A script cannot tell this from `/exit`.
Fix: return 0 for `aborted: Ctrl+C` only when the session began (`result.summary` starts with "chat session"); otherwise 2.

**F5. LOW, CONFIRMED-RUN: `/exit now`, `/quit please`, `/exit, bye` do not leave. They go to the model.**
`chat.py:461-472`. I ran 14 lines through `command_of`: `/help me`, `/exit now`, `/exit, bye`, `/fix the typo` all return "" (a message). A lone `/tmp` or `/work` returns "?" (the person is told "There is no command /tmp"). The rule is documented (DESIGN 7.9) and is better than review G's N7, but a person who types `/exit now` waits for a model turn and is still in the session. A lone single-segment path (`/tmp`) is still taken for a mistyped command.
Fix: if the first word is one of the leave commands and the rest is short, ask "end the session? (y/n)" or just leave; for a lone unknown word, send it to the model when it names a path that exists in the box (needs a call), or accept the cost and keep the message in the docs.

**F6. LOW, SUSPECTED: an arrow key can insert `àH` (or `àP`, ...) into the message when the console peek gives no answer.**
`console.py:176-189`. When `PeekConsoleInputW` returns `None` (the call fails, or only modifier records are waiting), `0xE0` is now taken for the letter `à` and the next code (the scan code, `H` for Up) is typed as text. My probe fed `a`, `0xE0`, `H`, `b` with no peek answer and got the message `aàHb`. This is the price of "a letter is never lost". I checked the struct layout (INPUT_RECORD 20 bytes, KEY_EVENT 16, offset 4: ran) and the `_PREFIXED_KEYS` list against the keys `getwch` announces with 0xE0. I could not test the real peek.
Fix: when the peek says `None` and a second key is already waiting, treat the pair as an arrow key unless the second code is a printable letter that is not a known scan code (`H P K M G O I Q R S` and the F-keys `\x85 \x86`). Or log the number of `None` answers so that a real session shows whether this happens.

**F7. LOW, SUSPECTED: Ctrl+C cannot interrupt the wait for the GPU lock inside `reload()` (and inside the start).**
`gpulock.py:66-73` (`reader.join(None if wait < 0 else wait + 60)`), `runner.py:454` (`lock.acquire()` in `reload`).
On Windows a `Thread.join` / lock wait is not interrupted by Ctrl+C in CPython (a long-standing issue). With the default `gpu_lock_wait_s = 0` the wait ends at once on `BUSY`, or after 60 s if WSL does not answer. With `gpu_lock_wait_s = -1` ("wait for ever") a chat message waits as long as the other agent holds the lock, with no Esc and no Ctrl+C. Not run: needs a real console and a held lock.
Fix: join in a loop of 0.2 s slices and look at `abort` and the exception state between slices; refuse `-1` for chat.

**F8. LOW, CONFIRMED-READ: the notes about what `chat` changes say "off in chat" and "own server" inconsistently.**
`THREAT-MODEL.md:289` (table: "The server's prompt cache | on | off") and `LAB-NOTEBOOK.md:1298` ("**off in `chat`**") hold only for `own_server = true` (`chat.py:816-829`). With `own_server = false` chat leaves the cache and `keep_alive` alone. `chat.py:816-823` says so; the two tables do not.
Fix: add "(own server)" in both.

**F9. LOW, CONFIRMED-READ: `server.py` is deliberately started without the Ctrl+C flag, and nothing says so where it matters.**
`server.py:64`, `winjob.py:23-37` (the comment does not name the server), `DESIGN.md:485-486`. Review G warned that giving the server the flag may make Ctrl+C seem dead during a model turn (a blocked socket read is not woken by Ctrl+C on Windows). Mutation I11 (add the flag to `ollama serve`) passes all 219 tests. Someone who follows the list "everything on the console should get the flag" breaks Ctrl+C mid-turn and no test says so.
Fix: a comment at `server.py:64` and one test that pins `creationflags` of the server as 0.

**F10. LOW, CONFIRMED-READ: `compact_chat`'s own docstring describes five stages; the code has six, and the numbers differ from `DESIGN.md` 7.3.**
`chat.py:146-150` (docstring: "Stage 5 (only if still above `hard_chars`)") against `chat.py:199-213` and `DESIGN.md:398-409` (step 5 = the older exchanges that were spared). The code comment at `chat.py:200-206` is right. Cosmetic.
Fix: renumber the docstring.

### Looked at and fine (one line each)

- Flags work on the real programs: `_run_bounded` with a real `docker version`, a 100,000-byte stdin feed, abort kill (0.62 s) and time-out kill (1.03 s); real `nvidia-smi`; real `wsl.exe` through `doctor`. No flag broke reading or killing.
- `winjob.py:36-37`: both constants are 0 on non-Windows, so `creationflags=0` is legal there.
- Reaper: still `OWN_CONSOLE` (`sandbox.py:215-217`). The test does not pin it (A5 survives), see section 3.
- `compact_chat`: 4,000 random histories, 0 orphan tool results, 0 answers after the wrong request, the current request always kept, no endless loop. The new last stage always deletes at least one message, so it ends.
- `LineConsole` now calls `idle` from its 0.1 s loop (`console.py:350`); tests with an open pipe show the box-end exit and the idle unload.
- `KeyConsole._key` `0xE0` handling: with a clear peek answer, `à` is kept and arrows are dropped (tests, plus my struct check).
- Config defaults (draft depth 2, batch 1,024): no code path assumes the old numbers. `bench/` replaces the whole options dict (`bench.py:171`), so the experiments keep their own settings; `eval-shipped.toml` and `shipped.toml` set both values. The start thresholds (14,500 MB RAM, 26,000 MB commit) were measured before the change; the extra 300 MB (the notebook's own number) fits inside their rounding margin of about 400 MB each. The only stale statement is `DESIGN.md:220-221` (section 5, item 1). No test pins the new defaults (G1, G2 survive).
- The session's end before the box's 12 hours: `time_is_up` margin is `max_wall_s + 600`; with the defaults a message accepted at the last moment still leaves about 590 s for a tear-down whose export step is limited to about 400 s. Tight but consistent. `chat_main` refuses a `max_wall_s` that would end the chat at once (`chat.py:809-814`).

## 2. Review G's findings, mutations and document mismatches, one by one

### 2a. Findings N1 to N15

| # | Status | Where it shows | What I ran |
|---|---|---|---|
| N1 two 49 % messages wedge the chat | **fixed** | `chat.py:199-213` (new last stage), `DESIGN.md:398-409` | `fuzz_compact.py` 4,000 histories, 0 faults. `test_two_big_messages_in_a_row...` passes. Mutation D1 (remove the stage) killed. |
| N2 model leaves a tray Ollama, next message loads it unguarded | **fixed** (but see F1) | `chat.py:674`, `runner.py:430-436`, `runner.py:438-466`; `chat.py:816-829` leaves `keep_alive` alone for a tray server | Probe: a vanished model goes through the full reload checks. `test_chat_changes_the_settings_of_its_own_server_only` passes. Mutations E6, E9, I12 killed. B11 (the real `model_loaded` closure) SURVIVES: the tests replace it with a lambda. |
| N3 second Ctrl+C kills the export | **fixed** (server left unflagged on purpose, F9) | `sandbox.py:87,360,632`, `gpulock.py:55`, `sandbox.py:217`, `watchdog.py:75`, `runner.py:258-271,510,568-571`, `runner.py:488-491` | Real `docker`, `nvidia-smi`, `wsl.exe` with the flags: work. Test pins the flags. Mutations A1 to A4, A6, C1 to C4 killed; A5 survives. A real Ctrl+C: not run. |
| N4 notebook says the cache is off, code does not | **fixed** | `chat.py:826-829` (`LLAMA_ARG_CACHE_RAM=0`, a config value wins) | `test_chat_changes_the_settings...` passes: `{"LLAMA_ARG_CACHE_RAM": "0"}` for the own server, `{}` for a tray server, a configured value wins. Notebook E12 cites the real server log. |
| N5 pipe input never ends or idles | **fixed** | `console.py:339-352`, `chat.py:621-625` | Three new tests pass (silent open pipe at the box's end, idle unload through a pipe). Mutations F3 and E5 are killed only by a hang. |
| N6 `à` swallows the next key | **fixed**, with a residual (F6) | `console.py:176-189` | `test_a_letter_is_never_lost...` passes. Mutations F1, F2 killed. |
| N7 words after a slash taken for commands | **fixed** for sentences; residual F5 | `chat.py:461-472` | 14 lines through `command_of`. E1 killed. |
| N8 failed hand-back is final; `unload()` never asks the server | **partly** | The question is asked now (`runner.py:414-421`, B3 killed). Not retried: `chat.py:634-635`, said in `DESIGN.md` 7.7. | H4 (remove the "was the GPU seen empty" check) SURVIVES: only the server question is pinned. |
| N9 unrelated alarm ends an idle session | **not fixed, now said** | `DESIGN.md` 7.7 last paragraph, `THREAT-MODEL.md` "An idle session can be ended by the PC" | Read. |
| N10 exception in unload/reload ends the session | **fixed** | `chat.py:630-633`, `chat.py:678` | Test passes. E10, E11 killed. |
| N11 watchdog reads `lock_held` twice | **fixed by design** | `lock_held` is no longer reassigned anywhere (`grep`: only `Watchdog.__init__`); the lent state is an `Event` read under the `handover` mutex (`runner.py:349-355`) | B1, B2, B10 killed. |
| N12 `max_wall_s` near 11.8 h ends the chat at once | **fixed** | `chat.py:809-814` | Exit code 2 is tested. E8 killed. |
| N13 Ctrl+C recorded as alarm, exit 1 | **partly** | `chat.py:858` (exit 0), `chat.py:91` HELP, `DESIGN.md` 7.5 | The reason is still `aborted: Ctrl+C` and there is no "chat session, N messages" line. New F4: exit 0 even when no session began. E3 killed. |
| N14 failed call relabelled "interrupted" | **fixed** | `chat.py:421-428` (only the box's own "the run is being ended" text) | The happy-path test passes. The negative case has no test: I6 SURVIVES. |
| N15 tear-down unloads with the lock released | **fixed** | `runner.py:538` (`gpu_touched` must be true) | `test_a_chat_that_ends_while_idle...` passes. B9, I4, I5 killed. |

### 2b. Review G's surviving mutations

| # | Now | Mutation I ran | Killed by |
|---|---|---|---|
| M1 reload no longer re-arms the lock check | killed | B2 (never `lent.clear()`), B10 | `test_a_lock_lost_after_a_reload_is_an_alarm_again` |
| M2 reload keeps the old VRAM baseline | killed | I3 | `test_the_reload_takes_a_new_reading_of_what_an_empty_gpu_is` |
| M3 `over.set()` never called at the box's end | killed, **by a hang** | E5 | `test_a_session_left_at_the_prompt...` waits for ever (no pytest time-out), so a regression shows as a stuck test run, not as a failure |
| M5 `keep_alive = 24h` also for a tray server | killed | E9, I12 | `test_chat_changes_the_settings_of_its_own_server_only` |
| M6 exit code ignores tear-down problems | killed | E2 | `test_chat_main_says_how_the_session_ended_with_its_exit_code` |
| M7 `session_time_limit` exit code becomes 1 | killed | E4 | same test |

### 2c. Review G section 4 (13 document statements)

| # | Statement | Now |
|---|---|---|
| 1 | "a line starting with a path goes to the model" | fixed: README and `DESIGN.md:590-608` now say "a sentence". Lone `/tmp` is "no command" and `DESIGN.md` says so. |
| 2 | "five commands" | fixed: `DESIGN.md` lists `/quit`, `/q`. |
| 3 | HELP says Ctrl+C "as /exit does" | fixed: HELP (`chat.py:91`) now says "end the session too; the changes are saved first", exit code 0. |
| 4 | what happens after the helper died | fixed: `DESIGN.md:459-492` explains it and the change. |
| 5 | `runner.py:10-11` "survives a second Ctrl+C" | fixed: now true (the press is held, not delivered). |
| 6 | "every check a start makes" | fixed: `DESIGN.md` 7.7 lists the checks and names the ones a reload leaves out. |
| 7 | 14 checks against 24 checks | fixed: both documents say 24 (I cannot tell which count is true). |
| 8 | notebook says chat turns the cache off, code does not | fixed in the code (N4). F8 remains for the tray server. |
| 9 | idle alarm and no retry not documented | fixed: `DESIGN.md` 7.7, `THREAT-MODEL.md`. |
| 10 | "what bounds a session is its box" (pipe input) | fixed in the code (N5); `DESIGN.md` 7.6 says why the helper thread exists. |
| 11 | "the server stops generating when the connection closes" | fixed: the sentence is gone (`grep` finds none). |
| 12 | `PROGRESS.md` silent about chat; `evals.py:114` comment | fixed: `PROGRESS.md` has chat rows; the `evals.py` comment now reads correctly (13,563 MB, 19,275 MB "a few seconds later") and the wait prints a line (`evals.py:118-121`). |
| 13 | "the first huge message problem is solved" | fixed: true now (step 5, `DESIGN.md` 7.3). |

## 3. Test quality: 57 mutations of the new code

I changed one thing at a time in the copy, ran the whole suite, restored the file. The project was not touched. 41 killed by a failing test, 4 killed only because the run hung (400 s time-out, marked H), 12 survived.

| Id | Mutation | Result |
|---|---|---|
| A1 | `NO_CTRL_C = 0` | killed (flags test) |
| A2 | `OWN_CONSOLE` loses `CREATE_NO_WINDOW` | killed |
| A3 | lock helper started with no flags | killed |
| A4 | `export_tar`'s `docker exec` without the flag | killed (the test counts the source text) |
| A5 | box reaper started with `flags = 0` | **survives** |
| A6 | `nvidia-smi` without the flag | killed (source text) |
| B1 | `unload` never sets `lent` | killed |
| B2 | `reload` never clears `lent` | killed |
| B3 | `unload` skips the `backend.loaded()` question | killed |
| B4 / B5 | `reload` skips the Ollama check / the GPU-memory check | killed |
| B6 | `reload` skips the memory check | killed |
| B7 | `reload` refused after taking the lock does not give it back | killed |
| B8 | `reload` early return (model still there) dropped | killed |
| B9 | `unload` leaves `gpu_touched` true | killed |
| B10 | `lock_in_order` ignores `lent` | killed |
| B11 | `model_loaded()` always true (the real closure) | **survives** |
| C1 | SIGINT never restored | killed |
| C2 | tear-down does not hold Ctrl+C | killed |
| C3 | a press during the tear-down forgotten (campaign not stopped) | killed |
| C4 | no "Ctrl+C: stopping" line | killed |
| D1 | last stage of `compact_chat` removed | killed |
| D2 | stage 3 may delete the protected recent exchange first | **survives** |
| D3 | last stage deletes the newest request | killed (H) |
| E1 | any word count is a command | killed |
| E2 / E3 / E4 | exit code: ignores problems / Ctrl+C is failure / time limit is failure | killed |
| E5 | `over.set()` never called | killed (H) |
| E6 | model asked about only after an idle unload | killed |
| E7 | `handed_back` always true | killed |
| E8 | no `max_wall_s` guard | killed |
| E9 / I12 | own-server settings also for a tray server | killed |
| E10 / E11 | exception in unload / OSError in reload not caught | killed |
| F1 / F2 | `0xE0` swallows the next key / is always an arrow | killed |
| F3 | `LineConsole` never calls `idle` | killed (H) |
| F4 | `LineConsole` idle clock not reset after a line | **survives** |
| G1 / G2 | default draft depth back to 4 / batch back to 512 | **survive** |
| H1 | `GpuLock.held()` ignores whether the helper process is alive | **survives** |
| H2 | `GpuLock.release()` does not end the job | **survives** |
| H3 | `wait_for_gpu_to_empty` always says "empty" | **survives** |
| H4 | `unload()` ignores whether the GPU memory was seen to empty | **survives** |
| I1 | `unload()` never calls `backend.unload()` | killed |
| I2 | `unload()` releases the lock before unloading the model | killed |
| I3 | `reload` keeps the old VRAM baseline | killed |
| I4 | tear-down unloads a model an idle chat already unloaded | killed |
| I5 | tear-down skips the wait for the GPU | killed |
| I6 | a failed call with its own error is relabelled "interrupted" | **survives** |
| I7 | stale `_asked` list after compaction | killed |
| I8 | key watcher stops watching the alarm when keys cannot be read | killed |
| I9 | `reload` lets `GpuBusy` through unconverted | killed |
| I10 | `idle()` ignores the box's end | killed (H) |
| I11 | `ollama serve` also started with `NO_CTRL_C` | **survives** |

Survivors, in order of how much they matter:
1. **H1**: no test runs the real `GpuLock.held()` with a dead helper. `Helper.poll()` in the tests always returns `None`. If `held()` stopped looking at the process, the watchdog's "the GPU lock was lost" alarm could never fire. The code is right today.
2. **H4, H3**: the VRAM reading in `unload()` and its +500 MB margin are not pinned by a test that fails when they go. The server question (B3) is.
3. **B11**: the real `model_loaded` closure in `runner.py` is never run by a test (tests put a lambda in its place). F1 sits exactly there.
4. **H2**: nothing checks that `release()` ends the job object (the "no helper left behind" rule).
5. **A5, I11**: the reaper's flags and the deliberate lack of a flag on the server are not pinned (F9).
6. **I6**: only the happy path of the "interrupted" relabel is tested.
7. **G1, G2**: nothing pins the new defaults.
8. **D2, F4**: minor.
9. Four of the "killed" mutations (D3, E5, F3, I10) end in a stuck test run, not in a failed assertion. A regression there looks like a hang. A `pytest-timeout` or a `timeout=` on the helper threads in those tests would turn each into a failure.

## 4. Statements in the documents that the code does not support

1. `docs/DESIGN.md:220-221` (section 4.7): "Draft depth | shipped (4); 2 in `configs/tuned.toml` ... Not the default until the task evals are run" and "Batch size | shipped (512); 1,024 in `configs/tuned.toml`". Both are now the defaults (`config.py:56-57`). Outside the parts you listed, but it contradicts the code and `README.md:70`.
2. `docs/DESIGN.md:629`: the harness waits for `/diff` "(up to 5 minutes)" and for an idle unload "(up to 90 seconds)". From the limits in the code: `/diff` is `reset` (20 s, 50 s if it fails) + export (300 s + 60 s) + the diff (60 s) = up to about 8 minutes. The unload is `backend.unload` (60 s) + the GPU look (30 s plus one 10 s `nvidia-smi`) + `backend.loaded` (30 s) = up to about 130 s.
3. `docs/DESIGN.md:485-486`: "The model server is left as it was: the tear-down after Ctrl+C ends it at once anyway." The console's Ctrl+C itself ends it, before any tear-down step (notebook E14, result 3: 858 MiB 0.4 s later). Harmless, but the sentence puts the cause in the wrong place.
4. `docs/DESIGN.md:489`, `THREAT-MODEL.md` (Ctrl+C paragraph), notebook E14 "What this does not show": "a second Ctrl+C ... is ignored". The code notes it, and for a campaign of evals acts on it after the clean-up (`runner.py:569-573`). For `chat` it is ignored in effect. Say "held".
5. `docs/THREAT-MODEL.md:289`, `docs/LAB-NOTEBOOK.md:1298`: cache "off in chat". True for `own_server = true` only (F8).
6. `paddock/chat.py:146-150`: stage list of `compact_chat` (F10).
7. `paddock/chat.py:802`: "2 it never started". A Ctrl+C during the load gives 0 (F4).
8. Everything else I compared with the code in the listed parts matched: the 10 h 50 min limit, the 24 checks (count not verified), the 20-minute idle default and `--idle-minutes 0`, `/quit` and `/q`, the 24 h `keep_alive` only for an own server, the check before every message, the watchdog staying on while idle, the four-per-second watch during a reload, the lock given back when a reload is refused.

## 5. What I did not check, and why

- Any real Ctrl+C, real key presses, `getwch` or `PeekConsoleInputW` on a real console: I may not send input to the desktop. I checked structure sizes and logic only. In particular I could not confirm that Ctrl+C reaches the main thread during a model turn with `own_server = false` (first-byte wait up to 600 s), or that a flagged `docker exec` never receives Ctrl+C.
- The lock helper's survival of a real Ctrl+C, Ctrl+Break and a hard kill with the new `OWN_CONSOLE` flags. The author's probe (E14) is the only evidence. I only saw that the helper starts, holds and releases the lock through `doctor`.
- Whether `LLAMA_ARG_CACHE_RAM=0` really switches the cache off in this Ollama build, `keep_alive` behaviour on a tray server, what `/api/ps` reports as the model name (F1 is shown with a fake that answers `qwen3:latest`; the real answer was not looked at because no model may be loaded).
- Any step of the tear-down reaching its time limit: I read the limits, I did not exercise them. The 680 s in F3 is a sum of limits, not a measurement.
- Docker and the box: no container was started. `export_tar` with real data was not run.
- `time.monotonic()` against a PC that sleeps, for `box_ends_at`. Not examined (as in review G).
- The measured numbers in the notebook and documents (24 and 14 checks, 12 of 12, 29 % faster, 45 servers, MB figures). Someone else checks them.
- `bench/` beyond reading how it builds `options`; `escape_tests.py`; `evalcheck.py`; `transcript.py`.
- The project changed while I read (see the first paragraph). If it changes again, the line numbers above may move.
