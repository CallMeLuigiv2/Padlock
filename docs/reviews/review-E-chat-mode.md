# Review E: chat mode (added 2026-12-10)

Reviewer: independent, no stake in the result. Read as of 2026-12-10: `paddock/chat.py`, `console.py`, `runner.py`, `loop.py`, `backend.py`, `server.py`, `watchdog.py`, `gpulock.py`, `sandbox.py` (call, reset, export_changes), `tools.py`, `cli.py`, `transcript.py`, `textsafe.py`, `evals.py`, `bench/hardkill.py` (the changed part), `tests/test_chat.py`, `tests/conftest.py`, the new test in `tests/test_review_c.py`, `README.md`, `docs/DESIGN.md` section 7.

Method. I read the code, then ran: `python -m pytest tests -q -p no:asyncio` once (175 passed); three throwaway snippets under `python -I` in `C:\Users\Owner\AppData\Local\Temp\claude\s\090523738573\scratchpad\review-e\` (`compact` on a chat-shaped history, a `LineConsole` on a pipe that stays open, `KeyConsole` with a fake keyboard); and 9 mutation runs of `tests/test_chat.py` only, in a COPY of `paddock/`, `tests/`, `configs/`, `sandbox/`, `evals/` in the same scratchpad (section 4). I did not run `python -m paddock`, docker, ollama, wsl or nvidia-smi, and I created no `STOP` file. The only project file written is this report. (Running pytest may have refreshed `__pycache__` folders in the project.)

Tags: CONFIRMED-RUN = shown by running code; CONFIRMED-READ = traced in the code; SUSPECTED = plausible, needs Windows console, Ollama or WSL at run time to show.

## 1. Summary

0 critical, 0 high, 7 medium, 13 low. I found no way for chat mode to skip a step of the tear-down: every exit I could construct (Ctrl+C at the prompt or during a turn, `/exit`, end of input, watchdog alarm in each state, failed reload, lost box, backend failure, harness exception) ends in the same `finally` of `run_task`. The weaknesses are about what is claimed (the GPU is "free" while the lock is held), about checks that are weaker than at the start (reload), about alarms that are only seen late (pipe input, `/diff`), and about the history and the keyboard.

## 2. Findings

### Medium

**1. MEDIUM, CONFIRMED-READ: an idle session gives the memory back but keeps the GPU lock, for up to 12 hours, and says "the GPU is free".**
chat.py:446-455 (`idle`), runner.py:427-428 (lock released only in the tear-down), chat.py:58, DESIGN.md 7.4/7.7, README "the GPU is free".
Scenario: you leave a chat open and go to bed. After 20 minutes the model is unloaded and the screen says "the GPU is free". The harness still holds `/tmp/gpu.lock` through the WSL helper, so the other agent's `flock /tmp/gpu.lock ...` waits until you come back or the box dies (12 h, `BOX_LIFETIME_S`). Nothing else ends the session: the watchdog deadline is None, there is no session time limit, and the idle code only unloads.
Fix: after the idle unload also release the lock (and take it again, with the same `refuse_if_gpu_in_use` / `refuse_if_gpu_memory_taken` / baseline steps, in `reload`), or at least say in the message and README that the lock is still held.

**2. MEDIUM, CONFIRMED-RUN: compaction on a chat history keeps the FIRST request for ever and leaves answers whose question was deleted.**
loop.py:139-147 (stage 3 deletes `messages[2:end]`, where `end` is the next assistant message) used by chat.py:208 (`_fit_context`). I ran `compact` on `[system, REQ1, steps, ANSWER1, REQ2, steps, ANSWER2, REQ3 (current), steps]`; the result was `[system, REQ1, ANSWER2, REQ3, ...]`: REQ1 stays (index 1 is never touched), REQ2 and ANSWER1 are gone, and ANSWER2 stands alone as an answer to nothing. The model reads "fix bug" followed by an answer about tests. `RESTATE` only repairs the CURRENT request (chat.py:209-217), and only when it was deleted, so the model has no way to know that REQ1 is old.
Scenario: a long working session; after the first compaction the model sometimes continues request 1 or refers to an answer it never gave.
Fix: in chat, protect nothing at index 1 but delete whole exchanges (user message through the answer) oldest first, and put a one-line note "older exchanges were removed" at the end, like `RESTATE`; or make stage 3 start at the oldest exchange boundary, not at index 2.

**3. MEDIUM, CONFIRMED-READ: the reload after an idle unload checks less than a start does.**
runner.py:354-362 calls only `refuse_if_memory_short` (RAM and commit). A start also runs `refuse_if_gpu_in_use` and `refuse_if_gpu_memory_taken` (runner.py:307-308, `min_free_vram_mb`) and reads a new baseline for "the GPU is empty again" (runner.py:310). After 20 minutes to 12 hours idle the lock still keeps the other agent out, but a program that does not use the lock (a game, a browser, your own Ollama with a model loaded) can have taken the VRAM. The reload then loads a 31 GB model next to it, and the end-of-session `wait_for_gpu_to_empty` compares with the OLD baseline.
Fix: in `reload`, run the two GPU refusals too (they raise `PreflightError`, which `converse` already handles), and re-read `vram_baseline`.

**4. MEDIUM, CONFIRMED-RUN: with `LineConsole` (stdin not a console) a watchdog alarm is not acted on while the program waits for a line; the same is true for `/diff` and the idle unload.**
console.py:210-222: `abort.is_set()` is only looked at between `readline()` calls. I ran it on `os.pipe()`: after `abort.set()` the reader was still blocked 1.5 s later and returned only when a line arrived. Same effect, with limits: `/diff` (`export_changes`, up to the export's 300 s) and the idle unload (`backend.unload()`, up to 60 s) run on the main thread in a place where `abort` is not looked at (chat.py:450, 552-560).
Scenario: `somecommand | python -m paddock chat`, the writer stays open and silent, memory runs low: the watchdog sets the flag and nothing happens; the model stays loaded until the next line. In a console the same only happens during `/diff` and the unload.
Fix: read the pipe in a helper thread and wait on a queue with a timeout so the abort flag is polled; pass the abort flag into `export_changes`; call `unload` from a thread joined in slices.

**5. MEDIUM, CONFIRMED-RUN: "backslash, Enter" removes a backslash from pasted text and from a message that ends in one.**
console.py:148-152. A pasted `pip install \` / `foo` arrives as `'pip install \nfoo'` (the continuation backslash is gone); typing `see C:\temp\` and Enter gives a line break, and after a second Enter the message is `'see C:\\temp'`. Pasted shell scripts, C macros and Windows paths lose characters silently and the model reads the changed text.
Fix: treat the backslash as a line-break marker only when the Enter was NOT followed by more input within `PASTE_GAP_S` (that is, not part of a paste); and let `\\` + Enter send a literal backslash.

**6. MEDIUM, SUSPECTED: Ctrl+C, the documented way to end a session, also reaches the model server and the lock helper, so the lock can be released while the model is still on the GPU.**
chat.py:80 (HELP: "Ctrl+C end the session"), console.py:13-17 and DESIGN.md 7.5 (which explain that Ctrl+C goes to every program in the console), server.py:64 and gpulock.py:52 (no `CREATE_NEW_PROCESS_GROUP`; the reaper in sandbox.py:205-215 does use it). The designer's own argument (7.5) implies that pressing Ctrl+C at the `you>` prompt interrupts `ollama serve` and `wsl.exe` too. If `wsl.exe` ends first, `flock` is released and the other agent may start while the tear-down (export, destroy, unload, stop server, wait for GPU) is still running; the watchdog then records "the GPU lock was lost" in `later`. This is the same in `run`, but there Ctrl+C is the exception; here it is advertised as a normal exit. Not shown: needs a real console.
Fix: start the server and the lock helper in their own process group (the flag the reaper already uses), so Ctrl+C reaches only the harness, which then ends them in the right order; and advertise `/exit` first.

**7. MEDIUM, CONFIRMED-READ: at the end of the box's 12 hours the whole workspace is lost without a warning.**
chat.py:58, runner.py:270, sandbox.py:186 (`sleep <lifetime>`), runner.py:405-406. The box (and its tmpfs `/work`) ends by itself after 12 h; the next tool call raises `SandboxError("the sandbox is gone")` (`sandbox_lost`, fatal) and the tear-down writes `{"note": "the sandbox was already gone"}` instead of `changes.patch`. Nothing tells the person at, say, 11 h, and `/diff` is the only way to save (it writes the patch to the run folder).
Fix: warn at 10-11 h, or write `changes.patch` at every idle unload and every 30 minutes; at least print the deadline in the "Ready" message.

### Low

**8. LOW, CONFIRMED-RUN (isprintable) and SUSPECTED (msvcrt): characters outside the Basic Multilingual Plane are dropped when typed or pasted.**
console.py:181. `'\ud83d'.isprintable()` and `'\ude00'.isprintable()` are False (run); `getwch` returns UTF-16 halves one at a time (from the msvcrt documentation, not run). An emoji, or a rare CJK character, vanishes from the message. Fix: join a high and a low surrogate before the `isprintable` test.

**9. LOW, SUSPECTED: the letter `à` (U+00E0) is taken for the prefix of an arrow key and swallows the next character.**
console.py:142-144 and 190-191. `\xe0` is both the extended-key prefix and a letter in French, Italian, Portuguese. With the fake keyboard `("caf", "\xe0", "x")` gives `'caf'`: the letter and the next key are gone. Real `getwch` output for `à` was not tried. Fix: only treat `\xe0` as a prefix when `kbhit()` shows a second code already waiting and that code is a known scan code.

**10. LOW, CONFIRMED-READ: a message that begins with `/` can never be sent to the model.**
chat.py:464 after `read_message` stripped the text (console.py:156). "/work/app.py fails, why?" answers "There is no command /work/app.py." The system prompt (chat.py:106) tells the model that its folder is `/work`, so people will write such paths. Fix: treat only the known command names as commands, or `//` as an escape.

**11. LOW, CONFIRMED-READ: an Esc character inside pasted text throws the whole pasted message away.**
console.py:169-175. Text copied from a coloured terminal can contain `\x1b`; the buffer is cleared and "(cleared)" is shown. Fix: while a paste is in flight (input waiting within `PASTE_GAP_S`) take `\x1b` as text (it is then shown by `visible`) or ignore it.

**12. LOW, CONFIRMED-READ: an unload that failed is reported as done, and the following reload may then refuse on the model's own memory.**
chat.py:450-455; `OllamaBackend.unload` swallows every error (backend.py:146-151). If the unload failed, the person is told the GPU is free; the next message calls `refuse_if_memory_short` while the model is still resident, which counts its own 22 GB as taken, and answers "make room" until the person closes programs. Fix: check `backend.loaded()` after the unload before printing the message.

**13. LOW, SUSPECTED: if the key watcher thread hits an exception it ends silently, and from then on neither Esc nor a watchdog alarm stops the model request or the command that is running.**
chat.py:507-512 (`except Exception: return`). The alarm is still seen between steps (`must_stop`, chat.py:190), so the delay is one model turn (up to 1,500 s) or one command (its timeout). `msvcrt.kbhit` rarely raises, so the likelihood is low. Fix: on an exception keep polling only `s.abort`, and tell the person that Esc is off.

**14. LOW, CONFIRMED-READ: `keep_alive = "24h"` replaces the person's configured value for the whole chat, whatever it was.**
chat.py:59, 585. With the default `own_server = true` this is covered by the Job Object (the server dies with the harness). With `own_server = false` (tray Ollama), a hard kill of the harness leaves the model on the GPU for 24 hours instead of 10 minutes; config.py:51-57 calls this timer the "third line of defence" and says it "is finite anyway, for the case own_server = false". The value itself is valid for Ollama (a duration string such as "24h"; I know this from Ollama's documented behaviour and have not run it). Fix: apply `KEEP_ALIVE` only when `cfg.model.own_server`.

**15. LOW, CONFIRMED-READ: when the box is lost, the later calls of the same turn have no result in the history.**
chat.py:281-284 appends `NOT_RUN` for the failing call only; `turn.tool_calls[at+1:]` get none. The session ends (fatal), so the history is never sent again; harmless today, but it breaks the rule the code states at chat.py:270-272. Fix: reuse the same loop as the `must_stop` branch.

**16. LOW, CONFIRMED-RUN: one very large message makes every later message `context_full` until `/clear`.**
console.py has no size limit; I ran a 400,000-character message through `ChatLoop.ask`: it ended `context_full`, and the next message ended `context_full` with no model request (3 messages in the history, 0 backend calls). `protected_count` always keeps the last step, and the huge message is part of it. DESIGN.md says `/clear` is the way out, so this is documented; the cost is that the person does not learn which message did it. Fix: refuse a message above a share of the window with a clear line, before it enters the history.

**17. LOW, CONFIRMED-READ: Esc (and `/diff`) kill EVERY process the model started in the box, not only the running command.**
sandbox.py:238-262 and 274-281 (`call` with `abort` calls `reset()`, which kills all processes). A development server started earlier with `nohup` ends with it. HELP says this for `/diff` only; DESIGN.md 7.5 says Esc kills "the command that is running". Fix: say it in the Esc line of HELP and README.

**18. LOW, SUSPECTED: a paste with CRLF line ends can double the line breaks.**
console.py:147-154: `"\r"` is followed at once by `"\n"`, so the `"\r"` counts as "more input follows" and the `"\n"` adds a second break. Windows Terminal normally sends `"\r"` only, so this depends on the terminal. Fix: treat `"\r"` + `"\n"` as one Enter.

**19. LOW, CONFIRMED-READ: chat has no per-message backstop in the watchdog.**
runner.py:352 sets `watchdog.deadline = None`. In a run, `deadline = max_wall_s + 5` is "a step that hangs" safety (watchdog.py:139-141). In chat the only bounds are the server time-outs (180 s of silence, 1,500 s a turn) and command time limits, as DESIGN.md 7.4 says; there is no bound on the main thread blocked inside `export_changes` / `unload` apart from their own limits. Fix: set `watchdog.deadline = monotonic() + max_wall_s + 5` in `ChatFront` at the start of each message and back to None while waiting for one.

**20. LOW, CONFIRMED-READ: documents and messages that the code does not bear out.**
(a) THREAT-MODEL.md and PROGRESS.md do not mention chat at all (the keyboard, the Esc path, the idle unload and the lock held while idle are new surfaces). (b) DESIGN.md 7.8: "`Console.write` does this for every caller, so there is no second way to print that skips it": `_raw` exists (console.py:86) and `chat_main` uses `print`; both only carry the person's own keys, paths and `visible`-ed text today, so this is accuracy, not a leak. (c) chat.py:85 `ENDINGS["interrupted"]`: "What the model did so far is kept"; a half-written answer or half-written thinking is not in the history (only whole turns are). (d) evals.py:111-113 comment "13,563 MB free, 19,275 seconds later" is not a sentence that can be right (probably MB). (e) evals.py:117: the up-to-60 s wait prints nothing, so the campaign looks hung before each attempt after the first.

## 3. Checked and found correct

- Tear-down. `converse` is called inside the `try` of `run_task` (runner.py:366), so `KeyboardInterrupt`, `LoadStopped`, `BackendError`, `TranscriptFull` and any other exception land in the same `except`/`finally`; the tear-down code is not duplicated. Idle-unloaded sessions still unload (harmless), stop the server, wait for the GPU and release the lock. After an alarm with an own server the unload is skipped and the server ended (runner.py:412).
- Alarms while a turn runs: the watcher (50 ms) turns `abort` into `stop`, which closes the model socket (`_SocketStopper`) and aborts the running command; `must_stop` also looks at `abort` before every turn and every call; an alarm ends the SESSION (`fatal`), Esc only the turn (chat.py:188-196). While waiting with a console: `read_message` looks at `abort` every 30 ms. During a reload: `load_model` obeys `abort` (runner.py:199, 213-214) and `converse` ends on `LoadStopped`.
- Every call of a turn that was stopped before it ran gets `NOT_RUN` (chat.py:273-274; tested with two calls). An aborted generation appends nothing, so the history never holds a partial assistant message. Nothing is ever inserted before the end: the harness notes (`_carry`, `EMPTY`, `CUT_OFF`, `REPEATING`, the warning, `RESTATE`) are all appended; the test checks that each request starts with the previous one.
- State between messages: `stop`, `finished`, `ctrl_c` are new per message; steps, tokens, errors, repeats, `last_call_key`, `backend_failures`, `empty_answers` are local to `ask`; `_carry` is cleared when sent and by `forget()`; the watcher is joined (2 s) before the next prompt.
- Screen: every text that can come from the model or the box passes `_Screen.write` -> `visible`, also streamed pieces (an escape is spelled out inside each piece, so splitting a sequence across pieces does not matter). `_raw` carries only the person's own printable keys, `"\n"` and the continuation marker; `LineConsole` echoes through `visible`. `/diff` prints the patch through `write`. The tool name and arguments go through `describe` -> `write`. `chat_main` prints `visible(result.reason)` and `visible(str(line))`.
- No model text reaches a host command line: `describe` only formats; `/diff` uses `export_changes` as before; the label and project come from the command line.
- Memory check before the model is loaded: the first load is the same code as a run; each reload calls `refuse_if_memory_short` (and the test counts two calls). (The reload is weaker than the start: finding 3.)
- `Toolbox(exclude=("finish",))` removes the tool from `specs` and `_schemas`, so a call to it is "no tool named" and the context estimate (`_tool_chars`) matches what is sent.
- `transcript.render` shows the `user` event through `safe_text`. `evals.py` waits only when `rows` is non-empty, outside the lock, and the pause is a wait only. `hardkill.py` `since_kill()` is defined before use and reads the clock after each look.
- Idle unload counts from the last key press, a typed key resets it, and it happens once (`loaded` flag). `keep_alive` "24h" is sent in both `load` and `chat`; a duration string is accepted by Ollama (from its documentation; not run here).
- The test suite passes (175).

## 4. Tests

Mutations, each in the copy, `tests/test_chat.py` only (46 tests, baseline all pass). A mutation that no test notices is a hole.

| Mutation | Result |
|---|---|
| time limit counted per session instead of per message (`started` kept on the loop) | **46 passed** (the time test asks one message only) |
| `if reply.fatal: break` removed from `converse` | **46 passed** (the alarm test ends anyway because the scripted console returns None when `abort` is set; `sandbox_lost` and `backend_error` are only tested at the `ask` level) |
| the watcher no longer turns `s.abort` into `stop` | **46 passed** (the alarm tests raise `abort` and `stop` together inside the fake box, or between calls where `must_stop` sees it) |
| `chat_main` returns 0 always | **46 passed** (no test of the exit codes 1 or 2) |
| `dog.poll_s` not put back after a reload | **46 passed** |
| `RESTATE` append removed | 1 failed (good) |
| `_carry` never set | 1 failed (good) |
| (skipped calls answered only for the first one) | 46 passed, but my mutation was too weak: the test has two calls, so one call is the whole range; a test with three calls, or with `stop` before the first call, is missing |

More that would not notice a regression:
- `\x03` in `read_message` / `escape_pressed` and the `except KeyboardInterrupt` in the watcher (`test_ctrl_c_seen_by_the_key_watcher_reaches_the_main_thread`, `test_ctrl_c_and_ctrl_z`, `test_escape_while_the_model_works`) test code that real Windows never runs: Python raises `KeyboardInterrupt` in the main thread only, and `msvcrt.getwch` does not return Ctrl+C (documented). They give assurance for a path that does not exist.
- The `FakeKeys` keyboard has no timing and no Unicode surrogates, no `\xe0` letter, no CRLF; the paste test decides by queue order, not by time.
- Esc tests use `escape=lambda: True`: every poll says "pressed". Nothing tests a press in the middle of a real request, the socket close, or the kill of a running command with the real `DockerSandbox.call`.
- All session tests use `ScriptedConsole`, which does not apply `visible`; only `Printer` + `_Screen` is tested for escapes. `/diff`, `/status`, the "Ready" and ending lines, and the `chat_main` prints are not tested through `_Screen`.
- No test runs real `compact` on a chat-shaped history (finding 2); the one that comes close (`test_a_long_turn_in_a_small_window...`) checks that tool results have their call and that the current request text is present, not that older requests and answers stay in pairs.
- Not tested at all: `LoadStopped` in `converse`; an idle session with the lock (finding 1); the reload's GPU checks (finding 3); `LineConsole` with a pipe that stays open (finding 4); `/diff` while an alarm is set; a 12 h box end; `make_console()` choosing between the two consoles; `--hide-thinking` through the CLI; the transcript `user` event in `show`.
- `test_the_command_line_has_chat` replaces `chat_main`, so `cli.py` -> `chat_main` -> `run_task` is covered only in pieces.

## 5. Not checked

- Anything that needs a real console, Ollama, WSL or Docker: how `getwch` returns `à`, emoji and Ctrl+C on this Windows version; whether Ctrl+C really ends `wsl.exe` or `ollama serve` before the harness reacts; whether a blocking `recv` delays the Ctrl+C KeyboardInterrupt on Windows during a long prompt read (probably, until the first byte or the stall timeout, but the server also receives the same Ctrl+C); Ollama's treatment of `keep_alive` and of an unload that is still running when a load starts.
- The speed, memory and timing claims in DESIGN.md 7.7 ("about 20 seconds", 10 GB RAM, 22 GB commit).
- `docs/LAB-NOTEBOOK.md`, `bench/*` beyond `since_kill`.
