# How paddock works, and why it is built this way

This file explains the harness itself. For what could go wrong and what stops
it, read `THREAT-MODEL.md`. For the measurements behind the speed settings,
read `LAB-NOTEBOOK.md`. Words in **bold** the first time are in the glossary at
the end.

## 1. What a harness is

A language model does one thing: you send it text, it sends text back. It
cannot run a command, open a file or remember yesterday. Everything that makes
it look like a worker is done by the program around it. That program is the
**harness**.

A harness has four jobs:

1. **Loop.** Ask the model, do what it asked for, show it the result, ask again.
2. **Tools.** Offer the model a list of actions and carry them out.
3. **Limits.** Decide where actions may happen and when the whole thing stops.
4. **Memory.** Decide what the model sees each time, because its window is finite.

A model's speed in tokens per second is fixed by the hardware and the server.
How fast a *task* gets done depends just as much on the harness: how much it
makes the model re-read each turn, how much useless output it feeds it, how
often it lets it wander. That is why this project measures both.

## 2. The pieces

```
paddock/
  config.py       every setting, in four frozen groups
  backend.py      talks to the model server (Ollama) over local HTTP, streams the answer
  server.py       starts a private model server for the run, and ends it
  tools.py        the six tools, and the gate that checks every call
  sandbox.py      starts the box (a Docker container), sends requests in, gets changes out
  loop.py         the agent loop, the stop rules, context management
  watchdog.py     host thread that watches RAM, disk, GPU temperature, the clock, the STOP file
  gpulock.py      takes the shared GPU lock through WSL
  winjob.py       makes child processes die with the harness (Windows Job Object)
  transcript.py   the run log (JSONL) and its safe replay
  textsafe.py     makes any text safe to print (spells out control characters)
  runner.py       one whole run: set-up, loop, tear-down, in the right order
  chat.py         chat mode: the loop for a conversation, what is shown, the session (section 7)
  console.py      the keyboard and the screen for chat mode
  escape_tests.py attacks the box; also the control run on an unlocked box
  bench.py        speed experiments
  evals.py        task set with pass/fail checks (the quality gate)
  evalcheck.py    checks those checks (each must fail unsolved and pass solved)
  cli.py          the command line
sandbox/
  Dockerfile      what is inside the box
  toolhelper.py   the small program inside the box that carries out requests
  exporter.py     the small program inside the box that packs the workspace, within limits
bench/            experiment files, prompts, raw results, two one-off probes
evals/            tasks, hidden checks, results
tests/            unit tests (no GPU, no Docker needed)
runs/             one folder per run (not in git)
```

Only the Python standard library is used. Reason: this harness is the thing
standing between an untrusted model and the PC, and every dependency is code I
would have to trust and keep updated. It also means there is nothing to install.

## 3. One turn, step by step

This is the first real run (2026-12-09). The task was "create sum.py that prints
the sum of 1 to 100, run it, then finish".

**Step A. The harness builds the request.** Three parts, always in this order:

```json
{
  "model": "orcarouter/Qwen4-35B-A3B-abliterated:mix-31g",
  "messages": [
    {"role": "system", "content": "You are an autonomous software agent ..."},
    {"role": "user",   "content": "Create /work/sum.py that prints ..."}
  ],
  "tools": [ {"type": "function", "function": {"name": "bash", "description": "...", "parameters": {...}}}, ... ],
  "think": "low", "stream": true, "keep_alive": "10m",
  "options": {"num_ctx": 8192, "temperature": 1.0, "top_p": 0.95, "top_k": 20, "num_predict": 6000}
}
```

**Step B. The model answers.** The answer arrives in small pieces (streaming).
The harness collects three kinds of content:

- `thinking`: the model's private reasoning ("Simple task.")
- `content`: text meant for a reader (often empty in agent work)
- `tool_calls`: `[{"function": {"name": "write_file", "arguments": {"path": "/work/sum.py", "content": "print(sum(range(1, 101)))\n"}}}]`

The last piece carries the server's own measurements: how many tokens the
prompt was, how many of those were reused from its cache, how long reading and
writing took.

**Step C. The gate.** `tools.py` checks the call: is `write_file` a real tool?
Are the arguments an object? Is `path` a string under 1,000 characters? Any
field that should not be there? A bad call never reaches the box. The model
gets a plain error message back and usually corrects itself on the next turn.

**Step D. The box.** The call becomes a small JSON request,
`{"op": "write", "path": "/work/sum.py", "content": "..."}`, and is piped into
`toolhelper.py` inside the container. The helper does it and answers in JSON.

**Step E. The result goes into the history,** as one more message at the end:
`{"role": "tool", "tool_name": "write_file", "content": "created /work/sum.py (26 bytes)"}`.
Then back to step A with a history that is two messages longer.

That run took three turns: write the file, run it, call `finish`.

## 4. Speed decisions inside the harness

### 4.1 Never change the start of the prompt

The model server keeps its internal work for text it has already read. This is
the **KV cache**. If this turn's prompt starts with exactly the same tokens as
last turn's, the server skips them and only reads the new tail.

In the first run, turn 2 had a 1,441-token prompt and **1,418 were reused**.
The server read 23 new tokens instead of 1,441.

This only works if the start really is identical, so the harness guarantees:

- The system prompt has no clock, no run id, no counter. `system_prompt()` is a
  pure function of the settings (tested: `test_system_prompt_is_identical_between_runs`).
- The tool list is built once and never reordered.
- History is append-only. A test checks that every request begins with the
  previous request, unchanged (`test_history_only_grows_at_the_end`).
- The model's own reply is sent back as it arrived, thinking included. One
  exception: tool-call arguments that arrive as text are turned into a JSON
  object first (or marked unreadable), so in that rare case the echo differs.

Experiment E03 measures what breaking this costs.

**Alternative I rejected:** putting "steps left: 12" in the system prompt each
turn. It helps the model plan, but it changes the first tokens every turn. The
harness instead adds one warning message at the *end* of the history at 80% of
the step budget.

### 4.2 Keep the model's thinking in the history

Qwen4's model card says earlier reasoning is preserved between turns by default
and that it was evaluated that way. Dropping it would both go against how the
model was trained and change the history (which breaks the cache). So thinking
is kept until compaction needs the space.

### 4.3 When the window fills up: cut rarely, cut deep

The **context window** (`num_ctx`) is the most text the model can see at once.
An agent's history grows every turn, so sooner or later it does not fit.

The cheap-looking fix is to trim a little every turn. That is the worst option:
every trim rewrites early history, so every turn loses the cache and re-reads
everything.

paddock does this instead (`compact()` in `loop.py`):

- Do nothing until the prompt passes **75%** of the window.
- Then cut down to **50%** in one go. The gap between the two marks is what
  buys many cut-free turns before the next one. (Engineers call a gap like
  this hysteresis.)
- Cut the cheapest losses first: (1) old tool output becomes a one-line stub,
  (2) old thinking is dropped, (3) the oldest whole steps are deleted, (4) only
  if it still cannot fit, the middle of recent outputs is cut.
- Never touch the system prompt, the task, or the newest quarter of the window.
- A stub never changes once written. So as long as stage 1 is enough, the
  front of the history stays identical across compactions and keeps its
  cache. Stages 2 and 3 remove thinking and whole steps from just behind the
  task, which changes the front, and the next turn then pays one full re-read.

The first version protected "the last 6 messages". A unit test with large
outputs in a small window showed it compacting on 9 of 13 turns, because six
big messages were more than the 50% target. Protecting a share of the window
instead of a count fixed it. That bug was found by a test, before any real run.

The model is told about this in the system prompt and advised to keep notes in
`/tmp/notes.md`.

### 4.4 Count tokens with the server's numbers

Only the server has the tokenizer, so the harness cannot count tokens itself.
It uses the server's count from the last turn for everything the server has
seen, and estimates only the new tail (characters divided by a ratio it learns
from the server's own numbers). After a compaction it estimates everything
once, until the next turn brings a fresh count.

From that estimate it also sets `num_predict` (the most tokens the model may
write this turn) so that prompt plus answer should fit the window. It is an
estimate, not a guarantee: the last stage of compaction only shortens tool
outputs, so a history full of very long model replies could still be over,
and then the server would cut it without telling the harness.

### 4.5 Do not feed the model junk

- A tool answer is capped (first part + last part + "N bytes not shown").
  The cap is at most a sixth of the window, so no single answer can crowd out
  the rest.
- The cap is applied **inside the box**. A command that prints 500 MB sends
  about 12 KB across the wall (tested: `limit-output-flood`).
- Six tools, not twenty. Tool descriptions are part of every prompt, and a
  small model chooses better from a short list. `bash` covers the rest.

### 4.6 Load the model once, in a server of our own, and drop it after

Loading this model takes about 17 seconds warm and over a minute cold. The
harness starts a private model server for the run, loads the model before the
first turn (so a failed load costs seconds, not a turn), keeps it loaded for
the whole run, and at the end unloads it and ends the server, because the
model occupies the whole GPU and another agent is waiting for the card.

Loading is also the most dangerous moment for the PC. The model takes about
11 GB of RAM and makes Windows promise 22 GB. The harness checks that this
room exists before it loads, and the watchdog is already running while it
does. `THREAT-MODEL.md` ("Memory") has the evening that taught me this.

### 4.7 Settings chosen by measurement

| Setting | Value | Experiment |
|---|---|---|
| Context window | 32,768 tokens | E04: costs 10% of writing speed against 8,192; bought for capability |
| Draft depth | 2 (the model ships with 4; `configs/shipped.toml` goes back) | E02, E09a: 2 writes 36% faster. The default since the task evals were run with it and without (E13) |
| Batch size | 1,024 (the model ships with 512) | E07, E09: reads 40% faster. Cleared by the same evals, together with draft depth |
| Threads, GPU memory margin, cache precision, memory mapping | shipped | E01, E05, E06, E08: no gain, or a gain that was not worth its risk |

The one idea behind most of these is in the notebook under "The price list":
the model does not fit on the GPU, so GPU memory is the currency, and every
feature that takes some pushes part of the model onto the slower CPU.

## 5. How a run can end

Every exit is decided by the harness. `reason` in `summary.json` is one of:

| Reason | Meaning |
|---|---|
| `finished` | The model called `finish`. The only "success" ending. |
| `stopped_without_finish` | It stopped calling tools; two reminders did not help. |
| `max_steps`, `max_wall_time`, `token_budget` | A budget ran out. |
| `too_many_errors` | Six malformed calls in a row. The model is flailing. |
| `stuck_repeating` | The same call with the same arguments four times in a row. |
| `context_full` | Even after compaction the prompt would not fit (a task bigger than the window). |
| `backend_error` | The model server failed twice in a row. |
| `sandbox_lost` | The box died and could not be recovered. |
| `aborted: ...` | The watchdog, the STOP file or Ctrl+C. The reason follows. |
| `setup_failed: ...` | GPU lock busy, the model would not load in four tries, or the box would not start. The model did no work. |
| `transcript_full` | The log reached its size budget. |
| `harness_error: ...` | A bug in the harness itself. The work done so far is kept and the tear-down still runs. |

The time limit and the kill switch are checked before every model turn **and
before every tool call**, and a command that is already running is cut short
when either fires. The first version only looked between turns. A reviewer
showed that the kill switch could then be up to 75 minutes late, because one
turn can hold many tool calls of up to ten minutes each.

A detail in `too_many_errors`: a command that exits with code 1 is **not** an
error for this count. Failing tests are normal work. Only calls the gate
rejected, or the box could not carry out, count.

## 6. The life of a run

```
checks (a model loaded in your Ollama? GPU memory already taken? room in RAM and in
        Windows' commit limit for the model? image built? disk OK?)
  -> take the GPU lock           (refuse if the other agent holds it)
  -> clear boxes left by a killed run; look at the GPU and the memory once more, now that the lock is ours
  -> start the watchdog          (it looks at memory four times a second until the model is loaded)
  -> start a private model server (port 11435), tied to the harness process
  -> load the model              (up to four tries: see "Load crashes" in the notebook)
  -> start the box and its reaper, copy the project in (a baseline tar is kept on the host)
  -> THE LOOP
  -> (evals only: kill what the model left running, then run the hidden check)
  -> save changes                (the watchdog is still running: see below)
  -> destroy the box
  -> unload the model            (skipped after an alarm or Ctrl+C: the server is simply ended)
  -> stop the private server and its model process
  -> stop the watchdog
  -> wait up to 30 s for the GPU memory to come back (only if this run put something on the GPU)
  -> release the GPU lock
  -> write summary.json
```

A stop (the STOP file, the watchdog) is obeyed between the set-up steps as
well as inside the loop, so it can take as long as the slowest set-up step
(copying a project in: up to five minutes) to be acted on.

Every tear-down step runs even if the one before it failed. Ctrl+C does not
interrupt the tear-down at all: from its first line on, and from the first
line of the code that answers a Ctrl+C, a press is only noted (7.5 says what
happens to it). Whatever went wrong is listed in
`summary.json` under `teardown_problems`, and `paddock run` prints it and
exits with an error code. A run that cleaned up badly must not look like a
clean run.

Two details in that order were found by review, not by me:

- **Saving the changes is the most dangerous step for the host,** because it
  reads files the model wrote. The first version read the whole workspace into
  memory and diffed it there; a reviewer measured 51 MB of host RAM per 1 MB
  of a certain kind of file, with the watchdog already stopped. Now a small
  program inside the box packs the workspace under a size budget, the host
  writes it straight to disk, compares files by fingerprint, and diffs only
  small text files, with a time limit. Those limits are what protects the
  host here. The watchdog also stays on until this is done, and since the
  third review it does so even when it has already raised its alarm. By then
  it can no longer stop anything (the abort flag is spent), but it records
  what the PC did, and `summary.json` lists any further alarm it saw.
- **The lock is released last, after looking whether the GPU memory is back.**
  The lock is a promise to the other agent that the card is empty. The
  harness waits up to 30 seconds for the memory to return and then releases
  the lock in every case, because holding it for ever would block the other
  agent for good. If the memory was not back, or could not be read, that is
  written into `teardown_problems` and the run exits with an error code.

## 7. Chat mode: a person at the keyboard

Added 2026-12-10. The first version was built for one case: a task goes in,
nobody watches, a folder comes out. `python -m paddock chat` is the other
case: you type, the model works in the box and answers, you type again.

The layout below is what the screen shows. The words in it are made up to
show the layout; they are not from a real session.

```
you> why does test_total fail?

  The test expects 15 and gets 10, so one item is skipped.      <- thinking, shown dim
  $ pytest -q                                                    <- a tool call
    exit code 1 (0.4s)  (+14 more lines)                         <- first line of its result
  read calc.py
    [lines 1-12 of 12]  (+12 more lines)

total() starts its loop at index 1, so the first item is never added:
    for i in range(1, len(items)):
Change the 1 to 0 and the test passes. Do you want me to make the change?

  3 turns, 212 tokens, 41 tok/s, 9 s, context 6% full
you> yes
```

### 7.1 A different loop, not a different harness

The decision that matters most: chat does not have its own set-up and
tear-down. `run_task` in `runner.py` takes an optional `front`. Without it,
the middle of a run is "one task until the model calls `finish`". With it,
the middle is a conversation. Everything before and after is the same code:
the checks, the GPU lock, the private model server, the memory check before
the load, the watchdog, the box, the patch at the end, the order of the
tear-down.

The alternative was a second function for chat that copies those 170 lines.
Then every fix to the tear-down would have to be made twice, and the four
reviews of that order would cover only one of the two copies.

So a person in the loop changes nothing about trust. The model is still
untrusted, it still works on a copy, and nothing is applied to your project.
There are still no approval prompts: the walls do that job, and a wall does
not get tired of being asked.

### 7.2 What ends a turn

In a run, a reply without a tool call is a mistake: nobody is reading, so the
harness reminds the model to keep working or call `finish`. In a chat that
same reply is the answer. So:

- A turn ends when the model writes text **without** a tool call.
- There is no `finish` tool in a chat. `Toolbox` leaves it out of the list
  the model is shown. A model that calls it anyway gets "there is no tool
  named finish" and carries on.
- The system prompt is a different one (`chat_system_prompt`): it says a
  person is reading, to do the work first and answer afterwards, and to quote
  the lines that matter, because the person cannot see `/work`.

### 7.3 The history across messages

The history still only grows at the end (4.1), and that now pays twice. Your
second message is appended to everything from the first, so the model server
reads only the new tail. A ten-message conversation is not re-read ten times.

Two things had to be built to keep it that way:

- **Notes for the model go at the end.** If its last turn was stopped (by
  you, or by a limit), it has to be told. That is put in front of your *next*
  message, not written back into old history.
- **Every tool call gets an answer, also one that never ran.** If you stop a
  turn between two calls, the second call gets the result "not run". A
  history with a call and no result is one the model was never trained on.

When the window fills up, old history has to go, and here the rule of a run
(4.3) is wrong. A run's history is one task and its steps: message 1 is the
task and is never touched, and the oldest steps are deleted. A chat's
history is many requests:

```
[system, request 1, steps, answer 1, request 2, steps, answer 2, request 3, steps so far]
```

"Keep message 1, delete the oldest steps" turns that into
`[system, request 1, answer 2, request 3, ...]`: your first question for
ever, followed by the answer to another one. The reviewer of the first
version showed this by running it. So chat has its own rule
(`compact_chat`), which deletes in this order:

1. old tool output, replaced by a one-line stub (as in a run)
2. the model's old thinking (as in a run)
3. the oldest **whole exchanges**: a request together with its steps and its
   answer. Never half of one, and never the exchange that is being worked on
4. the oldest whole steps of the current exchange. Its request stays, the
   way the task stays in a run
5. if it is still too big: the older exchanges that steps 1 to 4 spared
   because they are recent (the answer just before your new message, for
   example). Recent is worth keeping only while it fits

When step 3 or 5 removed something, the model is told at the end of the
history that older exchanges are gone. A test runs both rules over the same
history at 62 different sizes of cut: the chat rule never leaves an answer
without its question, and the run rule does. The second reviewer ran 4,000
random histories through the chat rule and found none either.

One message of yours may fill at most half of the window. A bigger one is
turned away before it enters the history, with a line that says so. Nothing
could ever cut it afterwards, and every later message would end with
"context full". Step 5 exists because of the case next to that one: the
second reviewer sent **two** messages of 49% each, and without step 5 the
first could not be removed (its answer counted as recent), so the
conversation was stuck until `/clear`.

### 7.4 Limits count per message

`max_steps`, `max_wall_s` and `max_generated_tokens` are the budget of one
message, not of the session. A message that runs into one stops the model's
turn and gives you the prompt back. The next message has a full budget, and
the model is told why it was stopped.

| A turn ends with | What happens to the session |
|---|---|
| an answer | goes on |
| Esc (`interrupted`) | goes on |
| `max_steps`, `max_wall_time`, `token_budget`, `too_many_errors`, `stuck_repeating`, `context_full` | goes on; `/clear` starts a new conversation if the context is full |
| `aborted: ...` (watchdog, STOP file) | ends, with the full tear-down |
| `sandbox_lost`, `backend_error` | ends, with the full tear-down |
| Ctrl+C, `/exit`, end of input | ends, with the full tear-down |
| `session_time_limit` (the box is about to end) | ends, with the full tear-down |

The loop looks at the clock between two steps. A step that is still going
when the time for one message is up (a long reply being written) is cut by
the same small thread that watches for Esc, one second after the limit.

A chat has no end time of its own, so the watchdog's run deadline is
switched off for it. What bounds a session is its box, which ends by itself
after 12 hours and takes its files with it. The first version let that
happen without a word, and the reviewer pointed out that the whole workspace
was then lost. Now the session ends itself earlier: once less than one
message's time limit plus ten minutes is left of the box's life, it stops
taking messages and tears down in order, so the changes are saved. With the
default limits that is 10 hours and 50 minutes after the start. The time is
printed when the session opens.

What bounds a step that hangs in spite of all that is the model server's
time-outs (180 s of silence, 1,500 s per turn) and each command's time limit.

### 7.5 Esc, not Ctrl+C

Stopping the model's turn needs a key. Ctrl+C is the obvious one and the
wrong one. In a Windows console, Ctrl+C is delivered to **every** program
attached to that console, not only to the harness. That includes the
private model server. So Ctrl+C cannot mean "stop this turn and go on".

Esc is an ordinary key. `console.py` reads it with `msvcrt`, in this process
only, twenty times a second while the model works. It sets a flag that ends
the request to the model server or kills the command that is running in the
box. Ctrl+C keeps the meaning it has in a run: end everything, with the
tear-down. In a chat that is an ordinary way to leave, so it gives exit
code 0 like `/exit`.

**What Ctrl+C did to the helper programs, and what was changed.** The first
reviewer suspected it and a probe on a real console showed it (notebook,
E14): the small WSL process that holds the GPU lock died at the first
Ctrl+C. The lock was free for the other agent while the model was still on
the GPU, which is the one order the lock exists to prevent. The same goes
for the `docker exec` that copies your changes out at the end, and for the
`nvidia-smi` that looks whether the GPU is empty: a second Ctrl+C, from
someone who thinks the harness hangs, killed them in the middle of the
tear-down. Three changes (`winjob.py` says which program gets which):

- The helper programs are started so that the console's Ctrl+C does not
  reach them. The harness still gets it, and ends each of them itself, in
  order. The model server is left as it was, on purpose: it gets the
  Ctrl+C itself and leaves the GPU at once (858 MiB in use 0.4 s later,
  E14). If it were shielded too, a Ctrl+C while the harness waits for the
  model's first word could seem dead.
- When Ctrl+C arrives, the harness says so on the screen straight away,
  with the fact that it is saving first, and then names each step of the
  clean-up as it starts.
- While the tear-down runs, a second Ctrl+C interrupts nothing. It is
  noted, answered with one line ("the clean-up goes on; it is not stuck")
  and, in a campaign of runs, acted on after the last step: the campaign
  stops. Every step of the tear-down has a time limit of its own. Nearly
  always the whole of it takes seconds. If the box does not answer, the
  limits add up to about ten minutes. Closing the window still ends
  everything at once (without saving).

### 7.6 Reading the keyboard without blocking

Python's `input()` waits until Enter, and nothing can interrupt it. That
fails in two ways here. A watchdog alarm while you are away could not end
the session, and the harness could not notice that you have been away.

So `KeyConsole` reads one key at a time and, between keys, looks at the
abort flag and reports how long nothing has been typed. It also makes paste
work: a pasted block delivers its characters faster than anyone types, so an
Enter followed by more input within 0.03 s is treated as a line break inside
the message. A stack trace pasted in arrives as one message, not as twelve.

Reading keys one at a time means handling what `input()` handles for you.
The cases, each found by the review or by trying it on a real console:

| Case | What the reader does |
|---|---|
| A line break typed by hand | Ctrl+J (or Ctrl+Enter). `\` then Enter does the same, as in Claude Code |
| A pasted line that ends in `\` (a shell script) | Kept as it is. The `\` rule only applies to an Enter that was typed |
| A message that ends in `\` (`C:\temp\`) | Enter, then Enter again on the empty line: the `\` is put back and the message is sent |
| Pasted text with Windows line ends | One line break per line, not two |
| The letter `à` | A letter. `getwch` announces an arrow key with the code 0xE0, which is also `à`. Only the console's own record of the key press tells the two apart, so the reader asks the console (`PeekConsoleInputW`). When the console gives no clear answer, it is taken for the letter: a letter must not be lost |
| An arrow or function key | Dropped, both of its codes. On a real console the second code is not seen by `kbhit`, which is why the first version of this fix let it through as a letter |
| An emoji | Arrives in two halves and is joined. (The old Windows console cannot draw it; Windows Terminal can.) |
| An Esc character inside pasted text | Dropped. Esc pressed by hand clears the message |
| Backspace | One character. It stops at a line break inside the message |

When the input is not a keyboard (a pipe, a file), `LineConsole` reads one
line per message and the end of the input ends the session. That path has no
Esc. The lines are read by a helper thread, because a pipe that stays open
and silent would otherwise keep the session from seeing a watchdog alarm,
the idle timer and the end of the box's life.

How this was tested: 24 checks on a real Windows console that nobody could
see. A small driver program put key events into that console's input buffer,
the way a keyboard does, and compared what the reader returned. Nothing was
sent to the desktop. One of them failed on the first try in a way the unit
tests, with their imitation keyboard, had not shown: the arrow key after the
`à` fix. The driver programs are in `bench/realconsole/`.

### 7.7 An idle session gives the GPU back

While the model is loaded it holds nearly all of the GPU's memory, about
10 GB of RAM and 22 GB of Windows' commit limit (notebook, E11). A chat
window left open overnight should not hold that.

After 20 minutes without a key press (`--idle-minutes`; 0 means never) the
harness gives the GPU back, in the order of a tear-down: unload the model,
look whether the GPU memory really came back, ask the model server whether
it still lists a model, and only then release the GPU lock. The box, its
files and the conversation stay. If the memory was not seen to come back,
or the server still lists the model, the lock is kept and the screen says
so. It is not tried again by itself: the lock then stays until your next
message or the end of the session.

Your next message takes the lock again and loads the model, after the
checks a start makes about the GPU and memory: is the lock free, is a model
loaded in your own Ollama, is the GPU's memory taken by something else, is
there room in RAM and in Windows' commit limit. (A start also checks Docker
and the sandbox image. Those do not change while a session is open.) If any
of them says no, the message is not sent and the session stays open, so you
can wait or close a program and send it again.

Before **every** message, not only after an idle unload, the session asks
the model server whether the model is still there. With the harness's own
server it always is. With `own_server = false` your own Ollama drops the
model by its own timer, and the next request would otherwise load 22 GB
with none of those checks.

The first version only unloaded the model. It kept the lock for as long as
the window stayed open while the screen said "the GPU is free", and it
checked only memory before loading again. Both were findings of the review.

The cost: the model server's cache is gone after an unload, so the first
turn after it reads the whole conversation again.

Two more things about memory in a chat. The model server's **prompt cache**
is switched off for a chat's own server: every `/clear` and every cut of
the history would put about 3 GB of RAM into it, for a conversation the
chat never returns to (notebook, E12). And the watchdog keeps watching
while the model is unloaded, so a PC that runs short of memory for another
reason (a browser, a Windows update) ends an idle session too. The changes
are saved, as with any ending.

### 7.8 What you see is cleaned first

Thinking, answers, tool calls and tool results all come from the model or
from the box. Every piece goes through `visible` (`textsafe.py`) on its way
to the screen, also while it is still streaming in. Text that tries to
repaint the terminal or set the clipboard shows up as `\x1b[2J`, spelled
out. `Console.write` does this for every caller in the chat code. Two
things do not go through it, and neither carries text from the model: the
echo of your own key presses, and the few lines `chat` prints after the
session is over, which are cleaned the same way where they hold anything
the model wrote. A test runs a whole session, commands included, through
the real screen code and looks for escape characters in what came out.

### 7.9 Commands and keys

| | |
|---|---|
| `/help` | the list |
| `/status` | context fill, speeds of the last turn, lowest free memory this session |
| `/diff` | what the model changed so far, as counts and the start of the patch |
| `/clear` | a new conversation; the files in the box stay |
| `/exit` | end the session |
| Enter | send |
| Ctrl+J, or `\` then Enter | a line break typed by hand |
| Esc | while the model works: stop its turn. While typing: throw the message away |
| Ctrl+C | end the session |

`/quit` and `/q` do what `/exit` does. A line is a command only if it is
one of these words and nothing else. Anything with a second word goes to
the model, whatever it starts with: `/work is empty, why?`, `/help me with
this`. A single unknown word with a slash (`/stauts`) gets "there is no
command", because it is more likely a slip than a message.

### 7.10 Limits of this version

- Nothing is applied to your project, as in a run. You read `changes.patch`
  and apply it yourself.
- Esc and `/diff` kill whatever the model left running in the box (a server
  it started, for example), not only the command of the moment. That is how
  the box stops a command, and how the files are kept still while they are
  copied out.
- A half-written answer is not kept when you press Esc. The steps the model
  had finished are.
- Keys typed while the model works are thrown away, except Esc.
- Backspace stops at a line break inside a pasted message. Esc clears the
  whole message.
- There is no history of earlier messages to scroll through with the arrow
  keys.
- If the model server fails twice in a row, the session ends. It is not
  restarted in place.
- A watchdog alarm is acted on within a twentieth of a second while the
  model works or while you type. It waits while `/diff` copies the files out
  and while an idle unload is under way. Both are short in practice. Their
  time limits add up to about 8 minutes for `/diff` and about 2 minutes for
  the unload, if the box or the model server does not answer.
- `/exit now` or `/quit please` is a sentence, so it goes to the model. The
  screen says so. Only the word on its own is the command.
- If the console cannot say what a key was, the reader takes the code 0xE0
  for the letter `à`. An arrow key would then leave two characters in the
  message. On the console this was tested on, the console always answered.
  It was not tested inside Windows Terminal.
- A model name is compared the way Ollama lists it (`qwen3` is
  `qwen3:latest`). The first version of the check before every message
  compared letter for letter and would have refused every message for a
  name without a tag (review H).
- A session's log has the size limit of a run's (100 MB). A session that
  reaches it ends.

## 8. Decisions and the alternatives I turned down

| Decision | Chosen | Turned down, and why |
|---|---|---|
| Where tools run | A Docker container | **A dedicated WSL distro**: by default WSL mounts `C:` inside every distro and lets it start Windows programs; both can be switched off, but root inside the distro can switch them back. **Directly on Windows**: no wall at all. **A full VM (Hyper-V)**: stronger, but Windows 11 Home has no Hyper-V manager and it would cost several GB of RAM this PC does not have while the model is loaded. |
| One box per run | Long-lived container, `docker exec` per call | **A new container per command**: cleaner, but about a second of start-up per call and no state between commands (a server the model started would be gone). |
| Writable space | RAM-backed folders with a fixed size | **A Docker volume**: survives a box crash, but has no size limit, so the model could fill the disk. The trade: a box crash loses the workspace. The transcript still has every command. |
| Getting changes out | A tar file packed inside the box under a size budget, stored on the host unopened, compared by fingerprint, small text files diffed | **Mounting a host folder**: gives the model a host path to write to. **Unpacking the tar**: Linux file names and links can do surprising things on a Windows disk. **Reading it all into memory** (the first version): the model decides how big the workspace is, so the model decided how much host RAM the harness used. |
| Tool-call format | The server's native `tools` field | **A home-made text format** ("write ACTION: ..."): works with any model, but the model was trained on the native format and the server already parses it. |
| Commands across the wall | JSON on standard input to a helper | **`docker exec box bash -c "<model text>"`**: puts model text on a Windows command line, where quoting rules are a known source of injection bugs. |
| Network | None, and no setting for it | **Allow-list proxy** (package mirrors only): reasonable later. Not built, because the simpler rule "you install, the model never does" covers it. |
| Approval prompts | None | You said you will not be in the loop. A prompt nobody answers is a hang. Walls replace approvals. Chat mode (section 7) puts you in the loop and still has none: the model works on a copy either way. |
| Chat mode | The same set-up and tear-down as a run, with a different loop in the middle | **A separate program for chat**: every fix to the tear-down would have to be made twice. **Your own Ollama's chat window**: no tools, no box, no record. |
| Stopping a turn in chat | Esc, read by the harness alone | **Ctrl+C**: a Windows console delivers it to every attached program, including the model server and the lock helper. |
| Model server | A private `ollama serve` on its own port, started for the run (and for each benchmark block) and ended with it | **Your running Ollama** (the first version): three problems. Server-level settings cannot be changed without restarting your Ollama. If the harness is killed, the model stays on the GPU for minutes after the lock says the card is free. And "unload the model" could hit a model you had loaded yourself. A private server is a child process: Windows ends it, and the model with it, the moment the harness process is gone. |
| GPU sharing | Take the other agent's own `flock` through WSL | **Checking `nvidia-smi` for other users**: racy. Two programs can both look, both see "free", both start. A lock cannot be half-taken. |

## 9. Glossary

- **Token**: the unit a model reads and writes. Roughly three to four characters of English or code.
- **Context window / `num_ctx`**: the most tokens the model can see at once, prompt and answer together.
- **KV cache**: the server's saved work for prompt text it has already read. Reused when the next prompt starts the same way.
- **Harness**: the program around the model that loops, runs tools and enforces limits.
- **Tool call**: a structured request from the model ("run this command") that the harness carries out.
- **Container**: a group of processes that the kernel shows a private view of the system: own files, own network, own process list. Not a virtual machine: it shares the kernel.
- **cgroup**: the kernel feature that puts ceilings (RAM, CPU, process count) on a group of processes.
- **Capability**: Linux splits root's powers into about forty pieces (mount, change clocks, raw network...). Dropping all of them leaves even root unable to do privileged things.
- **seccomp**: a filter that makes the kernel refuse certain system calls from a process.
- **setuid program**: a program that runs with its owner's rights instead of the caller's. `su` and `passwd` are examples.
- **tmpfs**: a folder that lives in RAM. It has a fixed maximum size and vanishes with the container.
- **flock**: a lock on a file that the kernel hands to one holder at a time and takes back when the holder exits.
- **MoE (mixture of experts)**: a model where each layer has many small sub-networks ("experts") and uses only a few per token. This model has 256 per layer and uses 8.
- **Draft head / MTP**: an extra small layer in this model that guesses several next tokens at once; the main model then checks the guesses.
- **Abliterated**: a model whose refusal behaviour has been removed by editing its weights.
