# Tests on a real Windows console

The unit tests use an imitation keyboard and an imitation GPU lock. These
scripts use the real things, without touching the desktop.

How: each driver is started in a console of its own that nobody can see. It
owns that console, so it can put key events into the console's input buffer
(`WriteConsoleInputW`), send it a real Ctrl+C (`GenerateConsoleCtrlEvent`)
and read its screen buffer. No key press or mouse move is sent to Windows,
and nothing is captured from the screen.

Start one from PowerShell like this, then read the files it writes next to
itself:

```
Start-Process python -ArgumentList '"bench\realconsole\keys\driver.py"' -WindowStyle Hidden -Wait
```

| Script | Needs | What it checks | What it writes |
|---|---|---|---|
| `keys/driver.py` (with `child.py`) | nothing | the key-by-key reader of chat mode: typing, a paste of three lines, Backspace, Esc, an arrow key, Ctrl+Z, Ctrl+C as a signal and as a character, the idle callback, the abort flag. 14 checks | `keys/results.jsonl` |
| `keys/driver2.py` (with `child2.py`) | nothing | accented letters, an emoji, pasted shell lines that end in `\`, a path that ends in `\`, Windows line ends, an escape character inside a paste. 10 checks | `keys/results2.jsonl` |
| `lock/probe2.py` | WSL (Ubuntu) | the GPU lock helper, on a test lock file: it must survive Ctrl+C and Ctrl+Break, and must die with a harness that is killed outright | `lock/probe2.log` |
| `lock/probe.py` | WSL (Ubuntu) | the probe that found the fault (notebook, E14): five ways to start the helper. It no longer shows the fault, because the harness now starts the helper with the flags that fix it | `lock/probe.log` |
| `ctrlc/probe.py` | nothing | the harness's own `run_task` with a stand-in model, lock and box: one Ctrl+C during the work, a second one during the clean-up. The clean-up must finish, say that it saw the second press, and release the lock last | `ctrlc/probe.log`, `ctrlc/child-output.txt` |
| `chat/driver.py session` | **the model**, Docker, WSL | a whole chat session: two messages, an idle unload that hands the GPU back, a reload, Esc, `/diff`, `/clear`, `/exit` | `chat/session/` |
| `chat/driver.py ctrlc` | **the model**, Docker, WSL | Ctrl+C in the middle of an answer: the GPU lock must stay taken until the GPU is empty | `chat/ctrlc/` |

The two chat drivers load the model. Run `python -m paddock doctor` first,
as before any model load.

What these scripts wrote on 2026-12-10, the evidence for E14 in the lab
notebook, is kept in `bench/results/realconsole-20261210/`.
