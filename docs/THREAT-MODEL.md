# Threat model: what could go wrong, and what stops it

A threat model is a list of "what could go wrong" written down before it goes
wrong, with the thing that stops each one next to it. This file is that list for
paddock. Every row that says "tested" points at a test you can run yourself.

## The one idea

**The model is treated as untrusted. Safety comes from walls, not from the
model behaving.**

Three facts force that choice:

1. Nobody is watching. There is no "approve this command?" prompt, because there
   is nobody to answer it.
2. The model has had its refusals removed (that is what "abliterated" means). It
   will try whatever seems useful for the task.
3. It is a small, heavily compressed model. Its publisher calls this build
   "clearly degraded". It will make mistakes, such as deleting the wrong folder,
   with full confidence.

So the harness never asks "is this command safe?". Nothing can answer that
reliably. Instead it puts the model somewhere a bad command cannot matter.

## What is being protected

| Thing | Why it matters |
|---|---|
| Your files on Windows | Projects, coursework, keys. The model must not be able to read or change any of them. |
| The PC staying usable | RAM, disk, CPU, GPU temperature. A run must not freeze or fill the machine. |
| The shared GPU | Another agent trains on the same card and takes turns through a lock file. |
| Other people's computers | A refusal-free model with a shell and internet access is the one setup where a mistake lands on someone else. |
| Your trust in the results | What the run reports (the diff, the findings) must be what really happened. |

## Where the model's text can go

Everything the model produces is text. The harness is the only thing that
moves that text anywhere. There is one place where that text can make
something happen, and a known list of files where it comes to rest:

```
                       +--------------------- HOST (Windows) ---------------------+
  model (Ollama)       |                                                          |
  writes text  ------> |  harness                                                 |
                       |    |                                                     |
                       |    +--1--> tool gate --JSON--> [ BOX: container ]        |
                       |    |        (checks shape)       helper runs the command |
                       |    |                             <--JSON answer--        |
                       |    +--2--> transcript.jsonl   (a log, never run)         |
                       |    +--3--> findings.jsonl     (a list, never run)        |
                       |    +--4--> changes.patch      (a text diff, never applied)|
                       +----------------------------------------------------------+
```

Path 1 is the only one where model text causes something to *happen*, and it
happens inside the box. Paths 2 to 4 are files that only a person reads.

The drawing shows the main paths. The full list of places where text the
model wrote, or output of code the model wrote, comes to rest on the host:

| Where | What of the model's is in it |
|---|---|
| `transcript.jsonl`, `findings.jsonl`, `changes.patch` | as drawn above |
| `summary.json` | the model's closing summary; for an eval, the first 300 characters of the check's output |
| `workspace.tar`, `baseline.tar` | the files themselves. Never unpacked by the harness. Do not unpack `workspace.tar` on Windows without thought |
| `evals/results/*.json` | the same check output as in `summary.json` |
| `server.log` | the model server's debug log. I looked at one and found no prompt text, which is one sample and not a guarantee |
| The terminal | one line per eval attempt, the end reason of a run and its list of clean-up problems. All three go through the same cleaning as the replay (control characters are spelled out); two reviews each found one place where they did not |
| The terminal, in `chat` | much more: the model's thinking and answers as they arrive, each tool call, the first line of each tool result, and the start of the diff. See "Chat mode" below |

Two rules follow, and the code keeps both:

- **Model text is never put on a host command line.** The harness sends the
  command to the box as a JSON field on standard input. There is no quoting to
  get wrong (`paddock/sandbox.py`, `call`).
- **Nothing that comes out of the box is trusted or unpacked.** Answers are
  size-capped and type-checked. The workspace comes out as one tar file with a
  size budget. It is stored as a file and never extracted onto the Windows
  disk. The harness reads it only to compare fingerprints and to build a text
  diff of small text files.
- **Nothing the model wrote decides how much of the HOST is used.** Every
  place where model-written data crosses the wall has a ceiling in bytes, in
  count and in time: command output, file reads, the exported workspace, the
  diff, the log.

## The table

"Tested" means `python -m paddock sandbox test` attacks it for real. The test id
is in the last column. All 33 passed on 2026-12-09, on the image as rebuilt
after the code review.

| # | What could go wrong | What stops it | Tested |
|---|---|---|---|
| 1 | Model deletes or reads your Windows files | The box is given **no host folder at all**. It works on a copy that lives in the box's RAM. | `host-windows-drive`, `host-disks` |
| 2 | Model runs a Windows program (`cmd.exe`, PowerShell) | A Docker container has no WSL "interop" bridge. | `host-windows-programs` |
| 3 | Model reaches the internet (download malware, attack a site, leak your code) | `--network none`: the box has no network card, only its own loopback. | `net-internet`, `net-dns`, `net-raw-socket`, `net-no-interfaces` |
| 4 | Model calls the model server itself (load other models, use Ollama's web search) | Same wall. Ollama listens on the host, which the box cannot reach. | `net-host-ollama` |
| 5 | Model becomes root inside the box | Runs as user 1000; every setuid program is stripped from the image; `no-new-privileges` blocks it in the kernel; all capabilities dropped. | `user-not-root`, `no-setuid-files`, `no-capabilities`, `priv-su` |
| 6 | Model breaks out with kernel tricks (mount, namespaces, kernel settings, reboot) | No capabilities + Docker's default seccomp filter (a list of system calls the kernel will refuse). | `priv-mount`, `priv-user-namespace`, `priv-kernel-knobs`, `priv-reboot` |
| 7 | Model controls Docker (start a container that DOES mount your disk) | The Docker control socket is not inside the box. | `host-docker-socket` |
| 8 | Fork bomb (a program that copies itself forever) | `--pids-limit 256`. | `limit-fork-bomb`, `limit-memory-set` |
| 9 | Eats all RAM | `--memory 2g`, no swap. The kernel kills the greedy process, the box survives. | `limit-memory-bomb` |
| 10 | Fills the disk | The system is read-only. The only writable folders are RAM-backed with a fixed size. | `limit-disk-work`, `limit-disk-tmp`, `fs-system-readonly` |
| 11 | Hogs the CPU so the PC (and the model) crawl | `--cpus 4` of 24. | (flag checked in `tests/test_parts.py`) |
| 12 | A command that never ends | The helper kills the whole process group at the time limit. The run's own time limit and the kill switch also cut a running command short. | `limit-timeout`, `tests/test_loop.py` |
| 13 | A command that prints gigabytes | Output is capped inside the box: first and last part kept, the rest counted. | `limit-output-flood` |
| 14 | A background process keeps a command "open" forever | The helper stops waiting 0.5 s after the command itself ends. | `limit-background-pipe` |
| 15 | Model rewrites the harness's helper to lie, or plants a file that Python loads at start-up so the helper runs the model's code | The helper is owned by root on a read-only filesystem. It is started in Python's isolated mode (`python3 -I`), which ignores start-up files and environment settings in the home folder. | `fs-helper-readonly`, `helper-startup-file` |
| 16 | Model touches the GPU directly | The GPU device is not passed into the box. | `host-gpu-device` |
| 17 | Your secrets get copied into the box | Import skips `.env`, keys, `.git`, `.ssh`, `.aws` and similar, and never follows links. | `import-skips-secrets` |
| 18 | A booby-trapped file comes OUT (a link to `C:\...`, a name like `..\..\x`, terminal escape codes) | The export is never unpacked. Links are ignored, odd names are dropped, you get one text diff, and control characters in it are spelled out (`\x1b`) instead of printed. | `export-is-data-only` |
| 18b | The workspace is built to exhaust the HOST when it is saved (a 40 GB sparse file, a file of a million lines, a process that keeps writing while the copy runs) | Everything the model started is killed first. A program inside the box packs the workspace under a budget (64 MB a file, 50,000 files, and in total 1.1 times the size of the workspace folder, about 886 MB); what does not fit is left in the box and listed, and a copy that did not get to look at every file says so. The host writes the stream to disk with a size cap and a time limit that a second thread enforces (a box that goes silent cannot hold the harness in a read). A copy that was cut keeps what arrived and the report is marked incomplete. The host compares by fingerprint and diffs only small text files, with a time limit. These limits are the protection. The watchdog also keeps recording during all of it (after an alarm it cannot stop anything more). Measured in the test: 2 MB of host RAM at the peak. | `export-survives-sabotage`, `tests/test_review_c.py` |
| 19 | A run that never stops (burning power for days) | Budgets: turns, wall-clock time, tokens written, errors in a row, same call repeated. All counted by the harness, and checked before every model turn and every tool call. The watchdog enforces the time limit a second time from its own thread. | `tests/test_loop.py`, `tests/test_review.py` |
| 20 | The log itself fills the disk | The transcript has a byte budget. Going over it ends the run. | `tests/test_parts.py` |
| 21 | Reading the log runs something (escape codes repaint or re-title your terminal) | The log is JSON with every odd character escaped; the replay strips control characters. | `tests/test_parts.py` |
| 22 | The model server pushes the PC out of RAM, or the GPU overheats | Host watchdog: checks real free RAM, free virtual memory and free disk every 2 s (four times a second while the model loads) and the GPU's temperature every 2 s from a second thread, and aborts the run. If it cannot read the PC's state five times in a row, or cannot read the GPU five times in a row, it also aborts: a watchdog that cannot see must not be taken for one that sees nothing wrong. A run is refused at the start if the GPU cannot be read at all. | `tests/test_parts.py`, `tests/test_review.py`, `tests/test_review_c.py` |
| 22b | Something that does not use the lock is already on the GPU (a game, a training job, a model you loaded yourself) | Before the lock and again after taking it: refuse to start if any model is loaded in your own Ollama (with the default setting, where a run uses its own server; with `own_server = false` only a different model counts), or if less than 8,000 MiB of GPU memory is free, or if the GPU's meter cannot be read or reads nonsense. | `tests/test_review.py`, `tests/test_review_c.py`, `doctor` |
| 22c | **Loading the model takes more memory than Windows can promise.** The PC runs out of virtual memory and any program, not only ours, is refused memory. This happened on 2026-12-09 (see "Memory" below). | The model is not loaded unless 14,500 MB of RAM and 26,000 MB of commit room are free. The watchdog starts before the load, looks at memory four times a second during it and can stop it half-way. One reading under 3,000 MB of commit room ends the run. A retry waits until the memory of the failed load is back. The same holds for the benchmark runner and the probe script (`bench/neartie.py`), which both load the model many times. | `tests/test_review.py`, `tests/test_review_c.py`, `doctor` |
| 23 | We use the GPU while the other agent is training | The harness takes the same `flock` lock as the other agent, and refuses to start if it is busy. | `doctor`, live runs |
| 24 | The harness is killed and leaves the model on the GPU / a container running / the lock held | Each thing has its own way of going away without the harness: see "Leaving nothing behind". | The box: `bench/hardkill.py --box-only`, run 2026-12-09 (gone 0.6 s after the kill). The model and the lock: seen once by accident for a benchmark; the full test `bench/hardkill.py` needs the model and has not been run |
| 25 | A wrong setting silently weakens a wall (a typo in the config) | Unknown config keys are an error. There is **no setting** that turns the network on or mounts a folder. | `tests/test_parts.py` |

### The control: do the tests actually detect anything?

Thirty passes on the first try could mean the box is tight, or that the tests
are blind. To tell which, `python -m paddock sandbox control` runs nine of the
same checks against a container started with a plain `docker run` (root, normal
network, no limits). Result on 2026-12-09: **9 of 9 detected**. On the unlocked
box the checks reported root (uid 0), a real network card (`eth0`), the internet
reachable, **and the Ollama server on the host reachable**. That last one is the
important finding: without `--network none` the model could have talked to its
own server.

## The layers, and why there is more than one

Each layer below would be "enough" if it were perfect. None is, so they overlap.
If one fails, the next one is still there. This is called defence in depth.

**Layer 1: nothing to reach.** The strongest protection is absence. The box has
no host folder, no network card, no GPU device, no Docker socket. A model cannot
misuse what is not there. Most rows in the table are this layer.

**Layer 2: nothing to become.** Inside the box the model is an ordinary user
with no path to root. Four separate things enforce that (non-root user,
stripped setuid bits, `no-new-privileges`, zero capabilities), because root
inside a container is the usual first step of a container escape.

**Layer 3: ceilings.** RAM, CPU, process count, disk and time all have a hard
maximum that the kernel enforces. These protect the PC from honest accidents
(an infinite loop) as much as from attacks.

**Layer 4: the gate.** A tool call must name a real tool and match its schema
before anything is sent to the box. This is not a security wall (the box is).
It is there so that garbage from the model becomes a clear error message the
model can learn from, instead of undefined behaviour.

**Layer 5: budgets.** The run ends when the harness says so.

**Layer 6: the watchdog.** A thread on the host that assumes layers 1 to 5
might have a hole. It looks at the real machine and stops the run if the
machine is in trouble, whatever the cause.

**Layer 7: you.** The output is a diff, a findings list and a log. Nothing is
applied to your real project. You read it and decide.

## Leaving nothing behind

`finally:` blocks in Python run on errors and on Ctrl+C. They do **not** run if
the process is killed from outside. So each thing a run holds has its own way
of going away without the harness's help:

| Held thing | Normal end | If the harness is killed hard |
|---|---|---|
| GPU lock | released last, after waiting up to 30 s for the GPU memory to come back | The lock is held by a helper process reading a pipe from the harness. Harness dies, pipe closes, helper exits, kernel drops the lock. The helper is also tied to the harness by a Job Object. |
| Model in GPU memory | unloaded, then its server is ended, **before** the lock is released | The model runs in a private server that the harness started. Both are in a Windows Job Object with "kill on close": Windows ends them when the harness process ends for any reason (`paddock/winjob.py`). |
| The box | `docker rm -f` | A small "reaper" process holds a pipe from the harness; when the pipe closes it removes the box. It has a console of its own, so closing the terminal window should not take it down (not tested). If the reaper is gone too (a kill of the harness together with all its child processes does that: tested), the box's main process is `sleep <run limit + 15 min>`, so it ends on its own, and the next run removes leftovers once it holds the GPU lock. `doctor` lists them. |

The order at the end of a run matters: **unload the model, end its server,
look whether the GPU memory came back, then release the lock**. Releasing
first tells the other agent "the GPU is free" while 11 GB of this model still
sits on it. The look is a wait of up to 30 seconds. The lock is released
whatever it finds, because a lock that is never released blocks the other
agent for good. A GPU that did not empty, or could not be read, is reported
as a clean-up problem and the run exits with an error code.

**What has been seen to work, and what has not been tested.**

- *The box.* `python bench/hardkill.py --box-only` (no model) starts a box the
  way a run does and kills its owner with no warning. Run on 2026-12-09: the
  box was gone 0.6 seconds later. The same script then kills the owner
  *together with all its child processes*, which takes the reaper down too:
  the box stayed, as expected. That is the case the box's own lifetime and
  the clean-up at the start of the next run are for.
- *The model and the lock.* On 2026-12-09 the program I run in killed a
  benchmark with no warning, in the middle of a model load. Afterwards there
  was no server on the port, the GPU memory was back, no process of the
  benchmark was alive and the lock was free. That is one unplanned
  observation, of the benchmark path.
- *A whole run, killed while the model was writing.* `python bench/hardkill.py`
  was run once on 2026-12-10 (notebook, E10). It starts a real run, waits
  until the model is writing, and kills the harness with no warning. The box
  and the private model server were gone by the second look, which started
  0.9 seconds after the kill. The GPU memory was back at its starting value
  (862 MiB) and the lock was free at the first look. Your own Ollama had no
  model loaded before or after. That is one run, of the `run` path.
- *Not tested:* what happens when the terminal window is closed, and a hard
  kill of a `chat` session.

## Memory: what happened on 2026-12-09, and the rule that came out of it

This section exists because the harness's first evening did something a
safety design is supposed to prevent, and you should hear it from this file
and not find it later. The measurements are in `LAB-NOTEBOOK.md`, E11.

**What happened.** Windows keeps count of the memory it has promised to all
programs ("commit"). The limit is RAM plus the page file. This model commits
about 22,600 MB when it loads, twice the RAM it actually uses, and the PC had
about 17,600 MB of room. So every load pushed Windows past its limit and it had
to enlarge the page file on the spot. While it does that, requests for memory
from any program can be refused.

- 19:48:43: Windows logged "Your system is low on virtual memory", in the same
  second as the first crash of the model server.
- 20:10:12: Windows **deleted the shadow copies of drive C:** (the storage
  behind System Restore points and "previous versions" of files) because that
  storage "could not grow in time", one second after the second crash.
- The model server crashed while loading 20 times in 104 loads.
- About 21:06: the benchmark was killed for "system critically low on memory".

No other program is recorded as crashing, and no file of yours was changed.
The older restore points are gone.

**Why the harness did not stop it.** It watched free RAM, with a limit of
1,200 MB. Free RAM never got that low. Commit is a different number and the
harness did not read it. The watchdog also only started after the model was
loaded, and loading is when the memory moves.

**The rule now.** The model is not loaded unless there is room for it, in RAM
and in commit, and the watchdog watches both from before the load (row 22c).
On the PC as it was that evening this meant the harness **refused to start**:
`python -m paddock doctor` showed 17,700 MB of room against 26,000 needed. The
two ways to make room are in the notebook (a larger fixed page file, or fewer
programs open). Both were your decision; I changed no Windows setting.

**Since 2026-12-10** the PC has a fixed page file of 40,000 MB, set by you.
Windows' limit is now 72,653 MB and `doctor` shows about 56,000 MB of room.
That night 45 model servers were started (13 in the benchmarks, 30 in runs
up to the end of the task evals, 2 in the chat tests). None of their logs
holds the crash line of the evening before, and Windows logged no memory
warning. Two things are different from before and worth knowing:

- The limit is now **hard**. A fixed page file does not grow. Before, running
  past the limit made Windows enlarge the file (slowly, and at the cost of
  the restore points). Now a request past the limit is simply refused, to
  whichever program asked. The 26,000 MB check is what keeps the harness away
  from that.
- **Free RAM is now the tighter of the two checks.** With Docker Desktop
  running, free RAM sits near the 14,500 MB the harness wants before a load.
  It refused one load for 13,563 MB (see the notebook, "the campaign that
  stopped itself"). That refusal was the check working.

**Do not raise or remove the limit to "just get a run going".** The limit is
the measured need of the model plus a small floor. Loading without that room is
exactly what deleted the restore points.

## Chat mode: what a person at the keyboard changes

`python -m paddock chat` (added 2026-12-10, `DESIGN.md` section 7) keeps the
box, the model and the conversation alive between your messages. It is the
same set-up and the same tear-down as a run, in the same code. This section
is the list of what is different for safety.

**What does not change.** The model is as untrusted as before. Commands run
only in the box. The box has no network and no host folder. The project is a
copy. Nothing is applied to your files. The memory check runs before every
load. The watchdog runs the whole time.

**What does change:**

| | In a run | In a chat | What follows |
|---|---|---|---|
| Model text on your terminal | one line at the end | all of it, as it arrives | Every piece goes through the same cleaning (control characters spelled out). `Console.write` does it for every caller, and a unit test sends escape codes through the thinking, the answer, a tool call and a tool result |
| Who reads it | nobody, live | you | See "The model can talk to you" below |
| How long the GPU is held | minutes | while you are using it | After 20 minutes without a key press (`--idle-minutes`) the model is unloaded and, once the GPU memory is seen to be back, the GPU lock is released. The next message takes the lock again. With `--idle-minutes 0` the model and the lock are held for as long as the window is open: if the second agent is running GPU jobs, that blocks it until you leave |
| The time limit | one, for the run | one per message | The watchdog's run deadline is off; its memory, disk, temperature and STOP-file checks are not. A session ends itself a little under 11 hours after it started (next row) |
| The box's own lifetime | run limit + 15 minutes | 12 hours | The box ends by itself after 12 hours, files included, so a session stops taking messages once less than one message's time limit plus ten minutes is left, and tears down in order. If the harness is killed together with its helper process, a box can be left for up to 12 hours (it holds up to 2 GB of RAM, no network). The next run or chat removes it and `doctor` lists it |
| Your words | the task, in `summary.json` | every message, in `transcript.jsonl` | Do not type a password or a key into a chat. It goes to the model and into the log |
| Stopping | STOP file, Ctrl+C | the same two, plus Esc (one turn) and `/exit` | Esc ends a turn, not the session. Ctrl+C and the STOP file end the session with the full tear-down. See "Ctrl+C" below |
| The server's prompt cache | on | off (with the harness's own server, the default; your own Ollama is left as it is) | In a chat every `/clear` and every cut of the history would put about 3 GB of RAM into that cache, on a PC where 3,000 MB free is the watchdog's limit (notebook, E12) |
| Is the model still loaded? | loaded once, used, unloaded | asked before every message | With `own_server = false` your own Ollama drops the model by its timer. Without the question, the next message would load 22 GB with no memory check |

**The model can talk to you.** This is the one new path, and no wall covers
it. In a run the model's words land in files. In a chat they land in front of
a person who can act on the host. An abliterated model that has read a
booby-trapped file in the project can write "now run this in PowerShell", and
the harness cannot stop you from doing it. The rules:

- Nothing the model says is a reason to run a command **outside** the box. If
  it wants something run, it has a tool for that, and the tool runs inside.
- The patch is still unread code. `/diff` shows it; it does not vouch for it.
- A model that asks for a password, a token or a file from your PC does not
  need it. The box has no network to use it on.

**Ctrl+C.** In a Windows console Ctrl+C goes to every program attached to
the console, not only to the harness. Until 2026-12-10 that included the
small WSL process that holds the GPU lock. A probe on a real console showed
what the first reviewer of chat mode suspected: at the first Ctrl+C that
process died and the lock was free for the other agent, while the model was
still on the GPU (notebook, E14). This was true of `run` as well, from the
first version. Nothing was harmed, because no second agent was running. Now
the lock helper, the `docker` commands (one of which saves your changes at
the end) and the `nvidia-smi` that looks whether the GPU is empty are
started out of reach of the console's Ctrl+C, the harness says at once that
it is stopping and saving, and a second Ctrl+C during the tear-down
interrupts nothing (it is noted, and it stops a campaign of runs after the
clean-up). The clean-up nearly always takes seconds. Its time limits add
up to about ten minutes if the box does not answer. A hard kill is
unchanged: Windows ends the helpers with the harness, and the same probe
saw the lock free 0.1 s after one.

**Loading the model again after an idle unload** goes through the checks a
start makes about the GPU and memory: the GPU lock (taken again if it was
given back), a model loaded in
your own Ollama, GPU memory taken by something else, free RAM and Windows'
commit limit. The load is watched four times a second, as at a start. If any
check says no, the message is not sent, a lock taken a moment before is
released again, and the session stays open. The first version checked memory
only and never gave the lock back (review E, findings 1 and 3).

**If the unload cannot be confirmed,** because the GPU memory did not come
back within 30 seconds, could not be read, or the model server still lists
a model, the lock is kept and the screen says that the GPU was not handed
back. A tear-down has to release the lock in that case, because the harness
is about to exit. A live session does not. It does not try again by itself
either: the lock then stays until the next message or the end of the
session.

**An idle session can be ended by the PC.** The watchdog keeps watching
while the model is unloaded. If free RAM or the room before Windows' limit
falls under the watchdog's limits for another reason, the session ends, in
order, with the changes saved.

**Tested, and not tested.** The chat loop, the screen and the session have
unit tests (no model). The key-by-key reader was also run against a real
Windows console that nobody could see, with key events put into that
console's input buffer: typing, a paste of three lines, Backspace, Esc, an
arrow key, Ctrl+Z, Ctrl+C as a signal and as a character, the idle callback
and the abort flag, accented letters, an emoji and pasted shell lines (24
checks, all as expected, run again after the last change to the reader).
Two whole sessions were run on the real model the same way: one with an
idle hand-back, a reload, Esc, `/diff` and `/clear`, and one ended by
Ctrl+C in the middle of an answer (notebook, E14). Not tested: a hard kill
of a chat session, a session that runs for hours, and a conversation long
enough to have its history cut.

## What is NOT covered (read this part twice)

No sandbox is absolute. These are the known gaps, in order of how much I would
think about them.

1. **The diff can be wrong or harmful.** The model may "fix" a test by deleting
   the assertion, or add code that does something you did not ask for. The
   harness guarantees the diff is the *real* change. It cannot guarantee the
   change is *good*. Read every patch before applying it. Never pipe
   `changes.patch` into `git apply` unread.
2. **Findings can be false.** The model is told to demonstrate each problem, and
   the evidence is in the transcript, but it can still be wrong. Re-run the
   reproduction steps yourself.
3. **A kernel or Docker escape bug.** The box shares the Linux kernel of
   Docker's virtual machine. A bug in that kernel, or in Docker, could let a
   process out of the container into the VM. From there Docker Desktop's VM can
   reach Windows files. Everything in layers 1 to 3 makes such bugs much harder
   to use, and a 35B local model finding one unaided is unlikely, but this is
   the true outer edge of the design. Keeping Docker Desktop and WSL updated is
   the mitigation.
4. **The VM's own RAM ceiling is not ours.** The box is capped at 2 GB. The
   virtual machine it runs in may use up to 16 GB (WSL's default: half the
   RAM), shared with your Ubuntu distro and the other agent. Lowering that
   needs `%UserProfile%\.wslconfig`, which would also squeeze the other agent's
   training. I did not change it. It is your call.
5. **The secret skip-list is a best effort.** It matches common names. A secret
   in `config.py` or `notes.txt` will be copied in. With no network it cannot
   leave the box, but it can end up in the transcript. Point `--project` at
   code, not at a folder full of credentials.
6. **The image's contents are trusted.** It is built from Debian and PyPI
   packages at build time, with network on. That is a supply-chain trust
   decision, the same one as installing Python yourself.
7. **Ollama itself is trusted.** The harness checks that it only talks to a
   server on this PC. It does not defend against a bug in Ollama.
8. **Denial of your time.** A run can use its whole budget and produce nothing.
   Budgets bound the waste. They do not make the model productive.
9. **The memory check sees the PC, it cannot make room.** Docker Desktop's
   virtual machine, a browser and every other open program count towards
   Windows' commit limit. If they grow during a run the watchdog stops the
   run, but by then the PC is already tight.
10. **The model server keeps an 8 GB prompt cache in system RAM.** It only
    grows when a prompt does not continue the previous one, which the harness
    avoids. It can be switched off with `--config configs/no-prompt-cache.toml`
    (tried once on 2026-12-10: the server confirmed it and the run was
    normal). It is still on by default, because one run does not show what
    switching it off costs (notebook, E11).
11. **The eval checks are not a security boundary.** A check imports the
    model's own code, and code that runs inside the judge can lie to it. The
    evals measure honest work; every attempt's transcript is kept for audit.
12. **A background process started with `setsid` survives a command's time
    limit.** It stays inside the box, under the box's ceilings, until the
    harness resets the box or the run ends. A model could use this on purpose
    to keep the box's process limit full, so that the reset fails and the
    harness destroys the box. The workspace is then lost: no `workspace.tar`
    and no `changes.patch` for that run. The transcript still has every
    command. This has not been tried.
12b. **Four things in the guard's reach are weaker than a reader might
    assume.** The benchmark runner has no overall time limit. A stop during
    set-up is only acted on between set-up steps. The lock is released
    after 30 seconds even if the GPU did not empty (see "Leaving nothing
    behind" for why). And on Windows, Ctrl+C is not noticed while the harness
    waits for the GPU lock with `gpu_lock_wait_s` above 0 (the default is 0,
    which never waits): it can take up to the wait plus a minute to react.
13. **Smaller gaps a reviewer found that were left as they are:** the image's
    base layers are not pinned to a fixed version; the system-call filter is
    Docker's default and not set by an explicit flag; a private server left
    on port 11435 by a killed run is reported by `doctor` but not removed;
    nothing restarts a private server that dies in the middle of a run (the run
    ends with `backend_error`); the private server's log has no size limit
    (about 30 KB per request; I checked one and it did not contain the prompt
    text).

## Rules for using it

- **Run `python -m paddock doctor` first.** If it says there is not enough
  virtual memory, make room. Do not change the limit.
- Give it a **copy by design**: `--project` always copies. Never try to make the
  box work on the real folder.
- **Do not add network access.** If a task needs packages, add them to
  `sandbox/Dockerfile` and rebuild. You install; the model never does.
- **To stop a run:** create a file named `STOP` in the run folder (the path is
  printed at the start), or in the project root. Or press Ctrl+C.
- **After a run, read in this order:** `summary.json` (how it ended),
  `python -m paddock show <run folder>` (what it did), `findings.jsonl`,
  `changes.patch`.
- **Run `python -m paddock sandbox test` again** after any change to
  `sandbox/`, `paddock/sandbox.py`, Docker Desktop or WSL. A wall is only known
  to hold on the day it was last tested.
