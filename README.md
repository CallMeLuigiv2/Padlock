# Padlock

A harness for abliterated local models, built so that using one is safe for
the computer it runs on.

An abliterated model has had its refusals removed. It will not decline a
task, so nothing about its behaviour can be relied on for safety. Padlock
gives such a model, running in Ollama, a set of tools and lets it work inside
a locked box, while keeping track of everything it did. The walls do the
work: no network, no host folders, hard ceilings, and a watchdog on the host.
Two ways to use it: hand it a task and walk away (`run`), or talk with it at
the terminal (`chat`).

Built for one setup: `orcarouter/Qwen4-35B-A3B-abliterated:mix-31g` on a Ryzen
9 5900X, 32 GB RAM, RTX 4070 12 GB, Windows 11 with Docker Desktop. It has
not been run anywhere else.

The repository is called Padlock. The program and its commands are named
`paddock` (`python -m paddock ...`), the name it was built under.

Two halves:

- **The harness** (`paddock/`): the agent loop, the tools, the sandbox, the
  budgets, the watchdog.
- **The lab** (`bench/`, `evals/`): experiments that measure how fast the model
  runs under different settings, and a task set that checks the faster settings
  did not make it worse at real work.

## Before the first run

`python -m paddock doctor` must pass. The line to watch is memory: the model
needs Windows to promise it about 22,600 MB, and about 10,000 MB of RAM. On
2026-12-09 the PC had room for 17,700 MB and loading the model anyway ran it
out of virtual memory. Since 2026-12-10 it has a fixed 40,000 MB page file and
`doctor` passes (about 56,000 MB of room). `docs/THREAT-MODEL.md` ("Memory")
says what happened and `docs/LAB-NOTEBOOK.md` (E11) has the measurements.

If `doctor` fails on RAM right after Docker Desktop has started, the cause is
usually the file cache of Docker's Linux virtual machine. This gives it back
without changing any setting:
`wsl -d Ubuntu -u root -- sh -c "sync; echo 1 > /proc/sys/vm/drop_caches"`.

## Read these, in this order

1. `docs/DESIGN.md`: how a harness works, how this one works, every decision and the alternative that was turned down.
2. `docs/THREAT-MODEL.md`: what could go wrong with an unsupervised model that has a shell, what stops each thing, and the test that proves it.
3. `docs/LAB-NOTEBOOK.md`: every experiment: the question, the guess made before the run, the numbers, the conclusion.
4. `docs/PROGRESS.md`: what is done, what is open, where to resume.

## Use it

Docker Desktop must be running and Ollama must be installed. Your own Ollama (the tray app) does not
have to be running: every run and every benchmark starts a model server of its own. Everything is run
from this folder.

```
python -m paddock doctor                 # read-only health check
python -m paddock sandbox build          # build the box image (once, needs network)
python -m paddock sandbox test           # attack the box: every attack must be contained
python -m paddock sandbox control        # same checks on an UNLOCKED box: every one must be detected

python -m paddock chat --project C:\path\to\a\project      # talk with the model: you type, it works and answers
python -m paddock chat --think low                       # quicker answers, less thinking

python -m paddock run --project C:\path\to\a\project --label audit ^
    --task "Audit this code for security problems. Demonstrate each one, then record it with report_finding."

python -m paddock --config configs\shipped.toml run ...  # the model's own two settings, in place of the faster defaults

python -m paddock show runs\<run folder>         # replay what happened
python -m paddock eval --validate                 # no model: prove each task check fails unsolved and passes solved
python -m paddock eval --label my-setting         # run the task set and score it
python -m paddock bench bench\experiments\e02-draft-prose.toml
python -m paddock report bench\results\<file>.jsonl
python -m pytest tests -q -p no:asyncio           # unit tests, no GPU or Docker needed
```

Since 2026-12-10 the harness runs the model with the two faster settings from
the lab: draft depth 2 and batch 1,024, in place of the 4 and 512 the model
ships with. In the task evals the model wrote 29% faster with them, and it
solved 12 of 12 attempts with them and 12 of 12 without
(`docs/LAB-NOTEBOOK.md`, E13).

Change settings with a TOML file: `python -m paddock --config configs\smoke.toml run ...`.
The settings and their defaults are in `paddock/config.py`. A key the harness
does not know is an error, not a silent no-op. That includes the names under
`[model.options]`, which are checked against a list in `config.py`, because
Ollama ignores an option it does not know without saying so. (Benchmark files
in `bench/experiments/` are not checked that way; there the server's own log
is read after each run to confirm the setting arrived.)

### Chat

`chat` loads the model once and keeps the box and the conversation until you
leave. `run` is for a task you hand over and walk away from.

- Type a message and press Enter. A pasted block of several lines is sent as
  one message. For a line break typed by hand, press Ctrl+J (or end the line
  with `\` and press Enter).
- While the model works you see its thinking (dim), each tool call and the
  first line of each result. `--hide-thinking` shows only "thinking ...".
- **Esc** stops the model's turn and gives you the prompt back. It also stops
  anything the model left running in the box. **Ctrl+C** ends the session:
  press it once and wait, the changes are saved first.
  Keys typed while the model works are thrown away.
- `/help`, `/status`, `/diff`, `/clear`, `/exit`. Only one of these words on
  its own is a command. A sentence, such as `/work is empty, why?`, is a
  message for the model.
- After 20 minutes without a key press the model is unloaded and the GPU
  lock is given back. Your next message takes the lock and loads the model
  again (about 20 seconds), after the same checks as at the start. If
  something else has the GPU by then, the message is not sent and the session
  stays open. `--idle-minutes N` changes the 20; 0 means never unload.
- A session can stay open for a little under 11 hours. Then it ends by
  itself, in order, with the changes saved. The time is shown at the start.
- It is the same box and the same rules as a run: no network, a copy of the
  project, nothing applied to your files. When you leave, the changes are in
  `changes.patch` in the session's folder under `runs/`.

`docs/DESIGN.md`, section 7, explains how it is built and why.

### What a run leaves behind

```
runs/<date>-<time>-<label>/
  summary.json      how it ended, counts, per-turn timings, what changed
  transcript.jsonl  every turn, every tool call, every result, resource samples
  findings.jsonl    what the model recorded with report_finding (only if it recorded something)
  changes.patch     text diff of the workspace against what went in
  baseline.tar      the files that went in (only with --project)
  workspace.tar     the workspace as it came out (never unpacked by the harness)
  server.log        the private model server's own log (only when the run used its own server, the default)
```

`changes.patch` and `workspace.tar` are missing if the run never got as far as
starting the box, if the box was already gone when the run ended, or if
nothing at all could be copied out of it. `summary.json` says which
(`reason`, `changes`, `teardown_problems`).

Nothing is ever applied to the real project. Read `changes.patch` before you
use any of it.

### To stop a run

Create a file named `STOP` in the run folder (its path is printed at the
start) or in this folder. Or press Ctrl+C. Either way the box is destroyed, the
model server is ended and the GPU lock is released.

A `STOP` file in this folder stops everything, including the next run: delete
it afterwards. The harness refuses to start while it is there and says so.

### Running without the GPU lock

The harness takes `/tmp/gpu.lock` inside the Ubuntu WSL distro before it
touches the GPU, so that a second agent's GPU jobs and this one take turns.
That starts WSL, which costs about 1,500 MB of the room a model load needs.
While nothing else uses the GPU, switch it off:

```
python -m paddock --config configs/no-lock.toml doctor
python -m paddock --config configs/no-lock.toml run --task "..."
python bench/neartie.py --config configs/no-lock.toml
```

The harness still refuses to start when the GPU is already busy. What the
lock adds is protection against a job that starts in the middle of a run, so
go back to the default as soon as a second agent uses the GPU again.

## The safety design in five lines

1. The model is treated as untrusted. Walls do the work, not the model's good behaviour.
2. Its commands run in a container with no network, no host folders, no root, no kernel privileges, and hard ceilings on RAM, CPU, processes, disk and time.
3. Model text is never put on a host command line. What comes out of the box is treated as data and never unpacked.
4. The harness, not the model, decides when a run ends. A host watchdog can end it too, and it will not let the model be loaded into a PC that has no room for it.
5. Every wall has a test that attacks it, and the tests have a control that proves they can fail.

## What the lab found so far

Every number is from this one PC and this one model. The question, the
method, the raw numbers and the limits of each are in `docs/LAB-NOTEBOOK.md`.

| Question | Result | Notebook |
|---|---|---|
| Is the box closed? | 33 of 33 attacks contained; the same tests detect 9 of 9 weaknesses on a box left unlocked | E00 |
| Do the faster settings cost anything on real tasks? | 12 of 12 attempts solved with them, 12 of 12 without | E13 |
| How much faster are they? | writing 34.1 to 43.9 tokens a second in the task evals (+29%) | E13 |
| Draft depth | the shipped depth (4) was the slowest tested; depth 2 writes 36% faster at this context size | E02, E09 |
| Batch size | 1,024 reads 40% faster than the shipped 512 | E07, E09 |
| Prompt layout | a prompt whose start changes makes the wait for the first word grow to 6.1 s by turn 6; a fixed start keeps it at 0.6 s | E03 |
| What does loading the model cost the PC? | about 22,600 MB of Windows' commit limit and about 10,000 MB of RAM | E11 |
| What does a long conversation cost? | about 2 GB of RAM in the server's snapshots. With the prompt cache on, a cut of the history keeps those and adds a copy of 0.8 GB | E12 |
| Does Ctrl+C keep the GPU lock in order? | not at first: the lock was lost at the first Ctrl+C. Fixed and measured again | E14 |
| What is left when the harness is killed? | nothing: no container, no model server, no model on the GPU, lock free | E10 |

The data behind the speed and task tables is in `bench/results/` and
`evals/results/`. The run folders and the model server's logs, which the
notebook quotes from, are not in the repository.

## Built with

Written by Claude Code (Claude Fable 5.2) for Luigi, December 2026. The rule
of the project is that the model that wrote something is not the one that
says it is right. Nine reviews by other models (Claude Sonnet for code and
documents, Claude Haiku for recomputing the numbers from the raw data) are
in `docs/reviews/`, and `docs/PROGRESS.md` says what each one found.

## Related repositories

Padlock is the safety net. The rest of the stack lives next to it:
[Alexandria](https://github.com/CallMeLuigiv2/Alexandria) (handbook and shared research),
[Tonghe](https://github.com/CallMeLuigiv2/Tonghe) (the inference engine) and
[Jiansu](https://github.com/CallMeLuigiv2/Jiansu) (the probe that measures and tunes any PC).
