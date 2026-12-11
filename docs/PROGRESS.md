# Progress: where this stands and where to pick it up

Last updated 2026-12-11 (his asks for a terminal app; see "Next"). The rest
is as of 2026-12-10, about 03:30.

## Read this first

**The harness works end to end on the real model, in both modes.** `run`
takes one task and works alone. `chat` is typing back and forth at the
terminal. The task evals are done, the fast settings passed them and are the
default now, and all five experiments that were waiting for the model have
been run.

The night of 2026-12-10 in one table:

| What | Result | Where |
|---|---|---|
| Task evals, shipped settings (draft 4, batch 512) | 12 of 12 attempts solved | notebook, E13 |
| Task evals, fast settings (draft 2, batch 1,024) | 12 of 12 solved, writing 29% faster | notebook, E13 |
| The fast settings as default | done (`paddock/config.py`); `configs/shipped.toml` goes back | notebook, "Where the settings ended up" |
| Hard kill in the middle of a run | nothing left behind | notebook, E10 |
| E02c controls, E09b second half, prompt cache switch | run | notebook, E02c, E09b, E11 |
| Chat mode | built; one whole session and one Ctrl+C session passed on the real model | `DESIGN.md` section 7; notebook, E14 |
| Model servers started that night | 45, none crashed (20 of 104 crashed the evening before) | notebook, "Load crashes" |

How the PC got here: on 2026-12-09 the experiments ran it out of virtual
memory and Windows deleted the restore points of drive C:. The harness now
refuses to load the model unless there is room. The owner set a fixed
40,000 MB page file on 2026-12-10, and since then there is room (about
56,000 MB against 26,000 needed). The account is in `THREAT-MODEL.md`
("Memory"), the measurements in `LAB-NOTEBOOK.md` (E11).

## The engine program moved out (2026-12-11)

Padlock is the safety net only (the owner's call). The engine work and its
research now live in their own public repositories:
[Alexandria](https://github.com/CallMeLuigiv2/Alexandria) (the handbook `PROGRAM.md`,
shared research, the experiment index),
[Tonghe](https://github.com/CallMeLuigiv2/Tonghe) (our own engine; research and
paper notes) and [Jiansu](https://github.com/CallMeLuigiv2/Jiansu) (the probe).
Padlock keeps E00 to E14 and will talk to Tonghe like any other server.

## Next: Padlock as a terminal app (the owner's asks, 2026-12-11)

Not started. His asks, in his order:

1. **One command.** Type `padlock` in a terminal and the app opens, the way
   `claude` opens Claude Code.
2. **The look of opencode** (a terminal UI).
3. **Conversations not tied to the project, unless Claude Code ties them.**
   Claude Code does tie them: it keeps each conversation under the folder it
   was started in (`~/.claude/projects/<folder>/`), and `--continue` and
   `/resume` show that folder's conversations. So Padlock does the same.
4. **Every check and the sandbox start when `padlock` starts.** No more typing
   `python -m paddock doctor`, starting Docker Desktop by hand, and so on.
5. **Quality of life for daily work.** The model is a work partner and at times
   a teacher, not only a tool for breaking and testing his projects.

Proposed plan (mine, waiting on his answers):

- **Phase 1, `padlock` and startup.** A `pyproject.toml` with a `padlock`
  command, installed once. The package stays `paddock` (his call of
  2026-12-10); only the typed command is new. On start, one screen ticks
  through: memory (saying which program to close if RAM is short), Docker
  Desktop (started if it is not running), the box image (built if missing),
  the GPU lock, then loading the model. `padlock doctor` stays for when a
  check fails.
- **Phase 2, the terminal UI.** Textual (Python), so the harness, its safety
  code and its tests stay as they are. It also replaces the hand-made
  keyboard reader that was never tested in Windows Terminal. First, a research
  pass on opencode's real screens. Then build to screenshots, and a critique by
  a different model. Every list and scroll gets letter keys and a mouse path,
  so no arrow keys are needed.
- **Phase 3, conversations per folder.** Saved, resumable (`padlock -c`,
  `/resume`), with titles. `padlock` in a folder that is not a project (his
  home folder, say) is a plain conversation with nothing copied. The first
  start in a folder asks before copying it into the box.
- **Phase 4, work partner and teacher.** Modes switched with Tab: Build,
  Plan (reads, does not change), Teach (worked example on a small toy first,
  then a question back; does not write his code for him), Attack (the
  original purpose). Also `@file`, `!command` in the box, a status bar
  (context used, tokens per second, RAM, GPU lock, box), a key for the
  thinking level, a `PADLOCK.md` read at start, copying a message, exporting
  a conversation.

Speed lead he raised the same day: **Strata** (github.com/Niko1221/Strata, MIT,
a Windows-ready engine for MoE models built on parts of llama.cpp). Checked
against its README, docs and release notes on 2026-12-11. Its big numbers on
a 12 GB card come from the **Compact** build (11.49 GB), which fits on the
card. Its own figures for an RTX 5070 12 GB are 112 tok/s for Compact, 29 for
Balanced and 27 for Ultra. A community run of an abliterated Ultra on the same
card got 21. The Ollama build here (30.9 GB) writes at about 44. There is a
third-party abliterated Compact (`SC117/Qwen4-35B-A3B-abliterated-Strata`, plus
an 11.5 GB table kept in RAM). Its tricks (a cache of the busiest experts on
the card, the CPU computing the other experts at the same time, prompt lookup)
live inside its engine, and Ollama has no switch for them. So trying it means
a second backend for Padlock through its OpenAI-compatible API, and an
experiment (E15): speed plus the 12 task evals against the current build.
Needs his OK: installing Strata (it updates itself), about 23 GB of downloads,
and the model runs.

Decided 2026-12-11: **`/apply` is allowed**, only when he types it, after
`/diff` has been shown. The model itself can never apply anything. **The
engine work comes first** (`docs/PROGRAM.md`). The terminal app waits for the
first engine numbers. Schemas are Mermaid diagrams in `docs/diagrams/`, plus
one page to pan around. Model runs for the engine experiments: he is asked
right before the first load. Testing the UI on the real model
needs his go-ahead for that batch of runs, as before.

## Decisions that are yours

Decided on 2026-12-10: **the name** (the repository is Padlock; the program
and its commands stay `paddock`, because a rename would touch the package,
the container and image names and every command in the documents, and
could not be shown to break nothing without new runs on the model) and
**the crash dumps** (the ten `llama-server.exe.*.dmp` files of 2026-12-09,
2.6 GB, deleted on the owner's say).

Still open:

1. **A licence.** The repository has none, so nobody else may reuse the
   code. Your other public repositories have none either.
2. **Prompt cache off for `run` as well.** It is off in `chat`. For `run` it
   is one line (`configs/no-prompt-cache.toml` has it). I recommend it: the
   cache cost 3 GB of RAM in the one long run of the night and cannot pay
   for itself here (notebook, E12). I left it because the evals ran with it
   on.
3. **Fewer context checkpoints.** The model server keeps up to 32 snapshots
   per conversation, about 2 GB of RAM. There is a switch. What they buy was
   not measured (notebook, E12).
4. **The raw logs.** Run folders (`runs/`) and model server logs are not in
   the repository. The notebook quotes from them. They can be added after a
   look at what they hold about the PC.

## What is done

| Piece | State | How it was checked |
|---|---|---|
| Agent loop, six tools, budgets, context management | built | 236 unit tests (`python -m pytest tests -q -p no:asyncio`) |
| Chat mode: conversation loop, key-by-key console, idle hand-back of the GPU, session end before the box ends | built on 2026-12-10 | unit tests; 24 key checks and a two-Ctrl+C probe on a real console; two sessions on the real model (E14) |
| Sandbox (Docker, no network, no host folders, ceilings) | built | 33 of 33 attacks contained; control: 9 of 9 weaknesses detected on an unlocked box. Both run again on 2026-12-10 after the last change to `sandbox.py` |
| Nothing left when the harness is killed | built | `python bench/hardkill.py` (E10), `--box-only` (E10b), and the lock helper alone (E14) |
| Getting changes out without trusting them | built | attack test `export-survives-sabotage` |
| GPU lock shared with another agent | built; survives Ctrl+C since 2026-12-10 | E14. Can be switched off with `configs/no-lock.toml` |
| Private model server per run, ended with the harness | built | every run of 2026-12-10 |
| Watchdog: RAM, commit, disk, GPU temperature, time limit, STOP file | built | unit tests; it ended one campaign on a STOP file |
| Memory guard before loading the model | built after E11 | unit tests; `doctor`; it refused one load on 2026-12-10 (E13) |
| Speed experiments E01 to E09 | done | `LAB-NOTEBOOK.md`; data in `bench/results/` |
| Task evals | done, both settings | E13; data in `evals/results/` |

## Checked by other models

The rule of this project: the model that wrote something is not the one
that says it is right. Reports are in `docs/reviews/`.

| Review | By | Subject | Outcome |
|---|---|---|---|
| A | Sonnet | the code | 1 critical, 3 high; all fixed |
| B | Haiku | every number in the notebook | 13 mismatches; all corrected |
| C | Sonnet | documents against code, and the fixes after A | 12 false statements, 11 bugs; fixed |
| D | Sonnet | the fixes after C | 13 findings (2 medium); 11 fixed, 2 written down |
| E | Sonnet | chat mode, first version | 0 critical, 0 high, 7 medium, 13 low |
| F | Haiku | the numbers written on 2026-12-10 before the evals | 1 mismatch (2 tokens), 3 wording notes; corrected |
| G | Sonnet | the fixes after E | 0 critical, 0 high, 4 medium, 11 low; of E's 20: 12 fixed, 6 partly, 2 not |
| H | Sonnet | the fixes after G | 0 critical, 0 high, 1 medium, 9 low; of G's 15: 12 fixed, 2 partly, 1 written down. It found no order of events with the model on the GPU and the lock free |
| I | Haiku | the numbers of E12 to E14 | 0 mismatches; 4 wording notes, all taken; 2 numbers are in no file and are marked so |

**The fixes made after review H have been checked by no other model.**
They are: comparing model names the way Ollama lists them (the medium
finding), holding Ctrl+C from the first line of its own answer, naming
each clean-up step on the screen, exit code 2 for a session that never
began, and a wait for the GPU lock that Ctrl+C can end. What checked them:
17 new unit tests (`tests/test_review_h.py`), each fix broken again in a
copy to see its test fail (14 of 14), and two probes on a real console
with no model (notebook, E14, Result 4). The real-model Ctrl+C session of
E14 ran on the code BEFORE these fixes.

## What is not done

1. **A chat long enough to have its history cut.** The cutting rule
   (`compact_chat`) has unit tests and a 4,000-case random test by a
   reviewer. No real session has reached a cut.
2. **A chat session of hours,** and the end of a session before its box
   ends (unit tests only).
3. **A hard kill of a chat session.** Same tear-down code as a run, which
   was killed for real (E10). Not shown separately.
4. **A Ctrl+C session on the real model with the newest code.** The
   second Ctrl+C during the clean-up was seen on a real console with a
   stand-in model (E14, Result 4). `bench/realconsole/chat/driver.py ctrlc`
   is the real-model version; it loads the model.
5. **The keyboard reader inside Windows Terminal.** It was tested on the
   classic console, in a window nobody could see. If an arrow key or an
   accented letter misbehaves in your terminal, that is where to look
   (`DESIGN.md`, 7.6 and 7.10).
6. **Harder eval tasks.** Both settings solved everything, so the evals
   cannot show a small loss (E13).
7. **The two memory questions** under "Decisions that are yours" (2 and 3).

## Order to resume in

1. Start Docker Desktop, then `python -m paddock doctor` until every line
   says ok. If the RAM line fails right after Docker starts, the README
   has the one command that gives the memory back.
2. `python -m paddock chat` (or `--project C:\path\to\a\project`). Enter
   sends, Ctrl+J is a line break, Esc stops the model's turn, `/exit` or
   Ctrl+C ends the session.
3. Items under "What is not done", in that order.

## What I changed outside this folder

- **Docker Desktop**: it was not running; I started it for the sandbox on
  2026-12-10 at 00:27 and stopped it when the work was done.
- **Two background programs closed** on 2026-12-10, with the owner's
  go-ahead, to make room in memory.
- **WSL**: the Ubuntu distro is started by the GPU lock helper.
  `/tmp/gpu.lock` was taken and released, never deleted. A test lock file,
  `/tmp/paddock-ctrlc-probe.lock`, is left there. The Linux file cache of
  the WSL virtual machine was dropped once, which changes no setting.
- **Crash dumps**: ten files, 2.6 GB, written by Windows on 2026-12-09
  because of my runs. Deleted by me on 2026-12-10 on the owner's say.
- **Restore points**: deleted by Windows on 2026-12-09 at 20:10:12 under
  memory pressure from my runs. Not recoverable.
- **Claude's memory notes**: files about this project.
- Not touched: `.wslconfig`, Ollama's settings, your running Ollama, the
  page file (the owner changed it himself).

## Known gaps

`THREAT-MODEL.md`, section "What is NOT covered", is the full list. The
three that matter most: a kernel or Docker escape bug is outside this
design; the diff the model produces must be read before it is used; the
memory check can see that the PC is tight but cannot make room.
