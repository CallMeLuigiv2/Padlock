# Review D: are the review C findings really dealt with, and what is wrong in the new code

Reviewer: independent, no stake in the result. Files read as of 2026-12-09 21:45-21:50 (runner.py 21:44:00, watchdog.py 21:43:09, sandbox.py and exporter.py 21:44:22, bench.py 21:44:53, evals.py 21:45:19).

Method. I read review C, then every file named in the brief in full, then the four documents at the places named. Besides reading I ran: `python -m pytest tests -q -p no:asyncio` (121 passed); 12 deliberate breakages of the code in a COPY of the project in the scratchpad (see section 5, "Do the tests test what they say"); `report_table` on all 12 old result files (no error); five throwaway snippets under `python -I` in `C:\Users\Owner\AppData\Local\Temp\claude\s\615197121398\scratchpad\verify-fixes\` (an import-only check of `neartie.py` and `hardkill.py`, the `compare` function of `neartie.py`, and three runs of `DockerSandbox.export_tar` against stand-in "docker" scripts). No project file was edited. The two probes at the bottom of section 6 are things I did that the brief did not list; they are disclosed there.

Tags. CONFIRMED = read in the code, or reproduced with a stand-in. SUSPECTED = plausible from the code, cannot be shown without Windows/Docker/Ollama at run time.

## 1. Summary

- Job 1, review C section 2 (12 document findings): **8 FIXED, 3 WRITTEN DOWN AS A LIMIT, 1 PARTLY FIXED** (finding 12, README list of files).
- Job 1, review C section 4 (11 numbered bugs): **11 FIXED**. Of the 9 smaller findings: **5 FIXED, 2 WRITTEN DOWN AS A LIMIT, 1 NOT FIXED** (Ctrl+C is not heard during `GpuLock.acquire`'s `join`), 1 informational.
- So **2 review C findings are not fully dealt with**: doc finding 12 (PARTLY) and the smaller finding "`Thread.join` / `Lock.acquire` are not interruptible by Ctrl+C" (NOT FIXED, and not written down anywhere, although PROGRESS.md says all findings were "fixed or written down as limits"). One more fix is not pinned by any test: the baseline for "GPU is empty again" is now taken after the lock (runner.py:262); removing that line leaves all 121 tests green.
- Job 2: **13 new findings**: 0 critical, 2 medium (one confirmed, one suspected), 11 low or low-medium. Worst: the workspace export's time limit does not work and a cut export throws the whole workspace away (reproduced).
- Job 3: **5 statements the code does not bear out** (section 4), none of them about the safety walls themselves.
- The two scripts that cannot be run (`bench/neartie.py`, `bench/hardkill.py`): both import cleanly, every name they use exists with the signature they use, and I traced every exit (section 3). I found no way for either to leave a server, a container or the lock behind in normal failure paths. `neartie.py` has one ordering weakness (finding 4); `hardkill.py` has only low findings.

## 2. Job 1: each review C finding

### 2.1 Document findings (review C section 2)

| # | Finding | Verdict | Evidence |
|---|---|---|---|
| 1 | "Watchdog stays on" is false after its first alarm | FIXED | watchdog.py:226 (no `return` after the alarm), later alarms kept in `self.later` (224-225); runner.py:333-340 stops the watchdog only after the export; `watchdog_later_alarms` in summary.json (runner.py:362); DESIGN.md:296-300 and THREAT-MODEL.md:111 say exactly this and say the abort flag is spent. Test `test_watchdog_goes_on_watching_after_its_first_alarm` fails when I put the `return` back. |
| 2 | "Lock released after the GPU memory is seen to be free" is only the happy path | FIXED | Code: `emptied` is `None` when nothing was read (runner.py:205), `None`/`False` go into `teardown_problems` (350-353), the baseline is now read after the lock (262), the wait runs only when this run put something on the GPU (229, 273, 278, 348). Docs: DESIGN.md:301-306 and THREAT-MODEL.md:177-183 say the lock is released in every case. Note: no test pins line 262 (breakage M9 below passed all tests). |
| 3 | "Exactly four places" | FIXED (document) | THREAT-MODEL.md:58-68 now lists summary.json, workspace/baseline.tar, evals/results, server.log and the terminal. The terminal row is accurate for what it names (evals.py:140-142, cli.py:81 use `visible`), but the list of terminal output is still incomplete: see Job 3, item 3. |
| 4 | README "unknown key is an error" untrue inside `[model.options]` / `[model.server_env]` | FIXED | config.py:147-171 (`KNOWN_OPTIONS`, `SERVER_ENV_PREFIXES`, both checked in `_merge`); README.md:60-65 now says what is and is not checked; `test_a_misspelt_model_option_is_an_error` fails without the check (M7). |
| 5 | Watchdog that cannot read the GPU does not abort; "five times in a row" overstated | FIXED | watchdog.py:185-187 (`require_gpu_reading`, `MAX_BLIND_CHECKS`), runner.py:84-88 refuses the start, config.py:128; THREAT-MODEL.md:115 is now exact. |
| 6 | Memory guard "the same everywhere" | FIXED (small residual, finding 5 below) | bench.py:122 (`refuse_if_gpu_memory_taken`), 146-154 (wait for free VRAM, `wait_for_memory` before every block incl. retries), 165 (poll 0.25 s); neartie.py:147 (`wait_for_memory` before every load incl. retries), 182-183 (watchdog at 0.25 s). The "four a second" rate is now realistic because the GPU is read by a second thread (watchdog.py:150-159). "No overall time limit for the benchmark" is written down (THREAT-MODEL.md:296). |
| 7 | `doctor` does not apply the 8,000 MiB rule | FIXED | runner.py:411-413 (row "GPU memory free for the model"). No test of this row. |
| 8 | "about 845 MB" | FIXED | THREAT-MODEL.md:111 says "about 886 MB"; code sandbox.py:341 (768 MiB x 1.1 = 885.8 MB). |
| 9 | "Even if Ctrl+C again" overstated between steps | WRITTEN DOWN AS A LIMIT | DESIGN.md:280-283 names the microsecond windows. Code unchanged (runner.py:321-355). The comment at runner.py:317-318 still says "even if Ctrl+C is pressed again while a step runs", which is true. |
| 10 | "Prompt plus answer always fits" | WRITTEN DOWN AS A LIMIT | DESIGN.md:182-186 now says "an estimate, not a guarantee", matches loop.py:148-157, 200-205. |
| 11 | "Reply sent back exactly as it arrived" | WRITTEN DOWN AS A LIMIT | DESIGN.md:126-129 names the exception; matches backend.py:223-230. |
| 12 | README: both Ollama needed; "all seven files" | PARTLY FIXED | Ollama part fixed (README.md:36-38, matches runner.py:67-72, bench.py:100). Files part: `findings.jsonl` and `baseline.tar` now carry "(only if ...)" (README.md:73, 75). But `server.log` is listed without "only with `own_server`" (server.py:63, the default but not the only case), and `workspace.tar` / `changes.patch` are said to be missing only "if the box was already gone" (README.md:80-81); they are also missing when set-up failed before the box started (runner.py:332 `if sandbox.started`) and when the export failed (sandbox.py:393-396 unlinks the tar). |

### 2.2 Bugs (review C section 4)

| # | Finding | Verdict | Evidence |
|---|---|---|---|
| 1 | neartie: no watchdog, reloads without a memory check, results only at the end | FIXED | neartie.py:182-183, 147 (before every attempt), 195 (saved after every arm), 196-198 (`GpuBusy`, `GpuLockError`, `PreflightError` caught), 161 (`BackendError` from `server.start()` is inside the retry). |
| 2 | hardkill: pipe buffering, waits full 300 s when refused, false positives | FIXED | hardkill.py:178 (`-u`), 95 (stops waiting when the child has ended), 200 (`boxes() == []`, None is not "gone"), 205 (a reading is required), 63-70 (`GpuLockError` caught). |
| 3 | Watchdog thread ends at its first trip | FIXED | see doc finding 1. |
| 4 | Exporter drops files silently when the walk is cut | FIXED | exporter.py:34-56 returns `(sizes, walk_cut)`; 101 puts `walk_cut` in the report; sandbox.py:574 makes `incomplete`; `test_an_export_that_did_not_see_every_file_is_not_called_complete` fails without it (M4). Residual: finding 8 below. |
| 5 | Bench stopped between blocks reports success | FIXED | bench.py:140-145 sets `stopped` before `break`; 238-240 adds a last-line check. No test of `run_experiment` exists. |
| 6 | Bench guard weaker than a run | FIXED | see doc finding 6; no deadline remains and is written down (THREAT-MODEL.md:296). |
| 7 | `wait_for_gpu_to_empty` runs always, baseline before the lock | FIXED | see doc finding 2; `test_a_busy_gpu_starts_nothing_and_unloads_nothing` now asserts `gpu.check` is absent (test_review.py:409) and fails with `gpu_touched = True` (M2). |
| 8 | Evals score harness aborts as model failures | FIXED | evals.py:43-44, 111-121: `aborted` and `setup_failed` stop the campaign, `harness_error` and `backend_error` are "void" (not scored, exit code 1, announced). `sandbox_lost` and `transcript_full` are still scored as FAIL; I read that as a choice (the model can cause both), not a bug. See finding 11 below for a caveat. |
| 9 | Raw model/check text on the terminal | FIXED | evals.py:140-142 and cli.py:81 use `visible`; test fails without it (M8). |
| 10 | Docker CLI unbounded while the lock is held | FIXED | sandbox.py:585-613 (`_docker_cli`, 60 s, 1800 s for the build) used by `image_exists`, `build_image`, `leftover_containers`, `remove_leftovers`; runner.py:104-105 turns it into a `PreflightError`, 256 into `setup_failed`. No test. See finding 9 for a Windows detail. |
| 11 | Memory reading shares a call with nvidia-smi | FIXED | watchdog.py:150-159, 197; `test_a_slow_gpu_reading_does_not_delay_the_memory_alarm` fails if the GPU is read inline again (M10). |

Smaller findings:

| Finding | Verdict | Evidence |
|---|---|---|
| bench: `unload()` called when `server.start()` refused | FIXED | bench.py:164-168 (`started`), 222-223. |
| Abort flag not looked at during `server.start()`, `sandbox.start()`, `import_tree` | WRITTEN DOWN AS A LIMIT (partly fixed in code) | `stop_if_asked` between the steps (runner.py:244-247, 275, 283, 289); within a step still late; THREAT-MODEL.md:296-297 and DESIGN.md:276-278 say so. |
| Any `BackendError` from `show()` reported as "not installed" | FIXED | runner.py:119-120 ("not installed, or the server did not answer"). |
| evalcheck: `most_common(2)` unpacking; `runner_up_count` never compared | FIXED | evalcheck.py:123-129; I recomputed the log: 38 / 9 / 9, expected.json says 38 / 9 (the check really compares now). |
| `held()` reads `self._proc` twice | FIXED | gpulock.py:87. No test (a race cannot easily be tested). |
| `Thread.join` / `Lock.acquire` not interruptible by Ctrl+C on Windows | **NOT FIXED** | gpulock.py:67 unchanged (`reader.join(None if wait < 0 else wait + 60)`); no document mentions it (searched all four). Suspected effect as in review C: Ctrl+C is heard only after the join returns (up to 60 s with `gpu_lock_wait_s = 0`). |
| `limit-fork-bomb` only covers a bomb in the helper's process group | WRITTEN DOWN AS A LIMIT | THREAT-MODEL.md:288-294 (item 12), including that a model could do it on purpose and that the workspace is then lost. "This has not been tried" is honest. |
| bench: partial rows of a given-up block stay in the table | FIXED | bench.py:269-274; `test_rows_of_a_block_that_was_given_up_are_not_counted` fails without it (M6). |
| INFO item (neartie logic reads correctly) | n/a | Re-read: `compare`, with `[]`, with equal runs and with a fork at position 1, gives sane output (probe). |

## 3. Job 2: new bugs, most severe first

### 1. MEDIUM, CONFIRMED (data loss) and SUSPECTED (hang): the export's time limit does not work, and a cut export is thrown away
sandbox.py:366-399 (`export_tar`).
- The deadline is compared with the clock only after a chunk has been read (line 370-372). `stdout.read(1 << 20)` blocks until it has 1 MiB or the stream ends. If the box or Docker goes quiet, the loop never gets to look at the clock. Reproduced with a stand-in "docker" that sleeps 8 s without writing: `export_tar(..., timeout_s=1.0)` returned after 8.1 s; a stand-in that never ends would never return. This happens in the tear-down with the GPU lock held and the abort flag already spent (`save changes` is a `step`, but a step has no time limit of its own).
- When the deadline or the byte cap does fire (`cut = True`, line 373-377), the client is killed, the exporter never prints its report line, so `report` is empty and `code != 0`, and line 393-396 raises `SandboxError` and unlinks the tar. Reproduced with a stand-in that writes 1 MiB every 1.5 s and `timeout_s=2.0`: `SandboxError`, no tar kept. So `write_patch`'s `report.get("cut")` branch and the note "the copy of the workspace was cut short" (sandbox.py:574-577) can not be reached by a time cut; the unit test hands it `"cut": False`. The design (partial export, flagged incomplete) is not what happens: a slow export loses `workspace.tar` and `changes.patch` entirely.
- Fix: run the read loop in a thread and kill the process from a timer at the deadline; on a cut keep the partial file and return `{"cut": True, "no_report": True}` instead of raising when `written > 0`; give `step()` a time limit for this step.

### 2. MEDIUM, SUSPECTED: when the watchdog aborts a model load, the load is not ended first
runner.py:339-346 (`stop watchdog`, then `unload model`, then `stop model server`), bench.py:221-224 and neartie.py:165-168 (`unload()` then `server.stop()`). `load_model` correctly gives up waiting when the abort flag is set (runner.py:156-159), but the load request is still running inside the server. The tear-down then asks that same server to unload (up to 60 s, backend.py:149) and only after that kills it, and in `run_task` the watchdog has already been stopped. If the unload request queues behind the load in Ollama (depends on Ollama; I could not test), a memory emergency during a load goes on for up to 60 more seconds, unwatched. Fix: if the abort flag was set while the model was loading (`LoadStopped`, or `model_used` and no `model_load` fact), call `server.stop()` first and skip the unload.

### 3. LOW-MEDIUM, CONFIRMED: a benchmark in which every block fails exits 0
bench.py:238-246. `given_up` blocks are counted as "ran" (`finished + given_up < planned`), so when all blocks fail three times the run prints only "FAILED" lines and an empty table and returns 0, without the INCOMPLETE banner. Fix: treat `given_up > 0` as incomplete (exit 3).

### 4. LOW, CONFIRMED: `unload()` and `server.stop()` are not separately protected in neartie and bench
neartie.py:165-169: `backend.unload()` can raise something other than `BackendError` (`_json` lets `ValueError` from `json.loads` through, backend.py:122; unload catches only `BackendError`, backend.py:150). Then `server.stop()` and the 3 s sleep are skipped, the exception leaves `one_arm`, `main` does not catch it (neartie.py:196-202), and `finally` runs `lock.release()` (205) while the private server is still alive; only the exit of the Python process (Job Object) ends it a moment later. bench.py:221-224 has the same shape but its outer `finally` (234-235) stops the server. Fix: `try: unload finally: server.stop()`.

### 5. LOW, CONFIRMED: the fast poll interval is applied late
watchdog.py:229 calls `self._quit.wait(self.poll_s)`, which reads the interval once per loop. bench.py:165 sets `dog.poll_s = 0.25` at the start of each block, but a wait that began with 2.0 s runs to its end, so the 4-a-second look starts up to 2 s late, around `server.start()` and the first load. `run_task` and `neartie` set the interval before `start()` and are not affected. Fix: wait in slices of at most 0.25 s, or have the setter set an event.

### 6. LOW, CONFIRMED: a stale `STOP` file in the project root ends every later run at once
runner.py:266, bench.py:114, neartie.py:182 watch `ROOT/STOP`; watchdog.py:163-165 returns "STOP file found" on every look; nothing removes the file and README.md:86-90 / THREAT-MODEL.md:317-318 do not say to. An eval campaign then stops with `aborted: STOP file found` for each attempt. Fix: say it in the README, or refuse at preflight with a clear message.

### 7. LOW, CONFIRMED: teardown problems are printed raw
cli.py:89-91 prints each line of `teardown_problems` without `visible()`, and so does the eval row. A line can carry text from the box (`export_tar` puts up to 300 bytes of the exporter's stderr into the error, sandbox.py:395-396, and runner.py:326 copies the message). Probably harmless today (the exporter's own errors are caught inside it), but THREAT-MODEL.md:68 presents the terminal paths as cleaned. Fix: `visible()` there.

### 8. LOW, SUSPECTED: the exporter's walk limit counts files, not directories
exporter.py:45-48 increments `walked` per file. A tree of very many empty directories is never cut and `os.walk` runs without a limit inside the box (the host does not notice, see finding 1). The 2 GB container memory limit bounds the number of inodes, so this is slow rather than endless. Fix: count directories too.

### 9. LOW, SUSPECTED: `_docker_cli` on Windows
sandbox.py:591 uses `text=True`, which decodes with the Windows ANSI code page. A `docker build` log containing bytes that cp1252 does not define (0x81, 0x8d, 0x8f, 0x90, 0x9d, for example inside the UTF-8 box-drawing characters some tools print) raises `UnicodeDecodeError`, which is neither `SandboxError` nor `OSError`, so `sandbox build` would end in a traceback. Also, after a timeout `subprocess.run` on Windows calls `communicate()` again without a limit, which can hang if a grandchild holds the pipe. Fix: `encoding="utf-8", errors="replace"`.

### 10. LOW, CONFIRMED: `remove_leftovers` does not check that the removal worked
sandbox.py:616-621 ignores the return code of `docker rm -f` and returns the names; runner.py:257-258 then prints "removed N sandbox(es)". Fix: check `returncode`, raise `SandboxError` if a box could not be removed.

### 11. LOW, CONFIRMED: void rows can hide a setting that makes the server fail
evals.py:44, 121, 125, 150-153: `backend_error` is "void", and the printed ratio ("N of M passed") counts only scored attempts. A setting under test (large batch, big context) that crashes the model server would produce voids, not fails. The exit code is 1 and the line says "(N more attempt(s) not scored ...)", so it is not silent, but the gate for "may these become defaults" (PROGRESS.md:74-77) should treat any void as "not passed". Fix: say so in PROGRESS.md, or count voids as failures for the gate.

### 12. LOW, CONFIRMED: bench and neartie end without looking whether the GPU emptied
bench.py:232-237 and neartie.py:203-205 release the lock right after `server.stop()` (neartie: after a 3 s sleep). Runs wait up to 30 s and report (runner.py:347-353). Also bench.py:146 ignores the value `_wait_for_free_vram` returns, so a block can load a 31 GB model onto a GPU that the previous block has not yet given back. Safety is not affected (the Job Object ends the server), but THREAT-MODEL.md:177-183 describes the end-of-run order as if it applied to everything that takes the lock.

### 13. LOW, SUSPECTED: `refuse_if_gpu_memory_taken` lets a nonsense reading pass
runner.py:89-90 returns without refusing when `used` is outside 0..total, although `require_gpu_reading` says "no reading means no run". The notebook (E05) documents that such readings exist; the watchdog has no matching rule, so a persistent nonsense reading disables the GPU guards without a message.

### Traces of the two scripts that cannot be run

`bench/neartie.py` `main()`:
1. `load_config()`, read `essay.txt`, create lock, event, watchdog (poll 0.25 s). A missing prompt file is a traceback before anything is started.
2. In the `try`: `refuse_if_gpu_in_use` (tray model loaded: `PreflightError`, print, return 2), `lock.acquire()` (`GpuBusy` / `GpuLockError`: return 2), `refuse_if_gpu_memory_taken` (return 2), `dog.start()`. Every return 2 runs the `finally` (`dog.stop()` on a thread that never started is safe, `lock.release()` with no process is safe).
3. Per arm, `one_arm`, up to 4 attempts: `wait_for_memory` 45 s (short: `Stopped`), abort check, new server, `server.start()`, `ask_watched`. `BackendError`, `OSError`, `RuntimeError` (the HTTP-500 crash) are printed and the loop goes on after `unload` (if started), `server.stop()`, 3 s sleep. `Stopped` is re-raised after the same cleanup. `ValueError` or `HTTPException` from `ask` (not in the except list) leave through `finally`, then `main`, uncaught: traceback, lock released in `main`'s `finally` (see finding 4 for the one weak spot).
4. Results are written after every arm (195). `Stopped` or Ctrl+C: message, return 3, earlier arms are on disk.
5. After all arms: write file; if any arm has no probabilities return 2; else print the comparison, return 0. `compare` handles empty and equal inputs.
I found no path that leaves a server running past process exit, a container, or the lock held.

`bench/hardkill.py` `main()` (full mode):
1. Reads `before` (VRAM, boxes, port, tray models). Docker or nvidia-smi silent: return 1. Leftover box or server: return 1. Nothing started yet in either case.
2. Starts the child run with `-u`. `wait_for_line` returns False when the child ends first (refused run, the current state of this PC) or after 300 s: return 1 ("never got as far"); a still-running child is `kill()`ed (a hard kill of a run in set-up, which is the very thing under test, but the script then says "nothing was tested" and does not tell you to run `doctor`).
3. After 10 s: `during` readings. `lock_free` acquires the lock for a moment (the child holds it, so it says busy). `OSError` from `wsl.exe` missing would be uncaught and leave the child run going; the run ends by itself with a normal tear-down.
4. `proc.kill()`, then up to 90 s of polling. Each "gone" needs a real reading (box list not None, port closed, VRAM read, lock acquired). Output file written; return 0 only if all four are gone and the tray is unchanged.
`--box-only`: refuses if a run box exists; starts the child, which starts a box (and its reaper); kills the owner two ways; removes the box itself in the second case; return 0 iff the first case worked. `subprocess.run([... "docker", "rm", "-f" ...], timeout=60)` raising `TimeoutExpired` (not caught) would end in a traceback with the box still there (it expires by itself after 600 s).
No finding above the "low" level.

## 4. Job 3: statements in the changed documents that the code does not bear out

1. THREAT-MODEL.md:80-83 ("Every place where model-written data crosses the wall has a ceiling in bytes, in count and in time: ... the exported workspace ..."). The export's time ceiling is not enforced while the box is silent, and a cut export is discarded rather than reported (Job 2, finding 1; reproduced). Same idea in 18b (THREAT-MODEL.md:111, "The host writes the stream to disk with a size cap ...").
2. PROGRESS.md:51 ("12 false statements and 11 bugs, fixed or written down as limits"). Two of the findings in review C's lists are neither: the doc finding 12 is only partly done (README file list) and the Ctrl+C / `join` finding is not fixed and not written down.
3. THREAT-MODEL.md:68 (terminal row: "one line per eval attempt and the end reason of a run"). Also printed to the terminal, uncleaned: the list of clean-up problems (cli.py:89-91). The statement is true for what it names, incomplete as a list.
4. README.md:67-81 ("What a run leaves behind"): `server.log` and `workspace.tar` / `changes.patch` conditions as in doc finding 12.
5. THREAT-MODEL.md:116 (row 22b): "refuse to start if any model is loaded in your own Ollama". With `own_server = false` only a model other than the configured one counts (runner.py:73-77), and `refuse_if_other_model_loaded = false` turns it off. With the default settings the sentence is right.

Also checked and true (selection): DESIGN.md 4.1 last bullet (matches backend.py:223-230), 4.4 last paragraph (loop.py:148-157, 200-205, 218-231), 4.6, section 6 order and the "only if this run put something on the GPU" clause (runner.py:348), THREAT-MODEL row 22 thresholds (5 blind looks, 2 s, 0.25 s, 3,000 MB, one reading for commit, two for RAM), 22c (14,500 / 26,000 and "a retry waits until the memory is back": runner.py:166-169), 25, "Leaving nothing behind" (reaper flags sandbox.py:207-213, `sleep <limit + 900>` sandbox.py:186, leftovers removed after the lock runner.py:256, `doctor` row runner.py:396-397), items 12, 12b and 13, README "Use it" commands and files (`configs/smoke.toml`, `tuned.toml`, the experiment file named, 121 tests; PROGRESS.md's "19 new" = 6 in test_bench_report.py + 13 in test_review_c.py, which I counted). One side note on text I was not asked to change: DESIGN.md:163-164 ("the front of the history stays identical across compactions and keeps its cache") holds only while stage 1 is enough; stage 2 and 3 (loop.py:131-147) remove thinking and whole steps from just behind the task, which changes the front.

## 5. Do the tests test what they say?

I broke the code 12 ways in a copy and ran the whole suite each time; each line is "breakage, did a test fail":
- Watchdog `return` after the first alarm: yes (`test_watchdog_goes_on_watching...`).
- `gpu_touched` always true: yes (`test_a_busy_gpu_starts_nothing_and_unloads_nothing`).
- Evals stop only on `setup_failed`: yes (`test_a_watchdog_stop_ends_the_campaign...`).
- `walk_cut` removed from `incomplete`: yes.
- `emptied` true on no reading: yes.
- `load_trials` without the filter: yes.
- Option check removed: yes.
- `visible` removed from the eval print: yes.
- GPU read inline in the watchdog again: yes (the slow-GPU test is a real test: it would hang the alarm).
- `stop_if_asked` disabled: yes.
- Free-VRAM refusal disabled: yes.
- **Baseline for the GPU check taken before the lock (runner.py:262 changed): no test failed.** That fix is unpinned.

Not tested at all (fixes whose removal no test notices): `run_experiment` (finding 5's `stopped`, the `started` guard for `unload`), `image_exists` to `PreflightError`, `_docker_cli` timeouts, `remove_leftovers`, `check_model`'s new message, the `doctor` VRAM row, `evalcheck`'s data-question part (needs Docker for the other tasks), the reaper's creation flags, `GpuLock.held`, `neartie`, `hardkill`, the cli return code 2 for `setup_failed`. `test_an_export_that_did_not_see_every_file...` passes `"cut": False` by hand, so it says nothing about whether a real cut reaches `write_patch` (it cannot, finding 1). `test_a_stop_during_setup_is_obeyed...` waits a fixed 0.8 s for a 0.25 s poll; it can fail on a very slow machine, it cannot pass wrongly. The lifecycle tests use fakes for lock, server, backend and box, as before.

## 6. What I did not check, and what I did that the brief did not list

Not checked:
- Anything that needs Docker, WSL, Windows APIs or Ollama at run time: whether the box image really contains the new `exporter.py` (escape-report.json is dated 21:48:29, after exporter.py 21:44:22, but a file date does not show a rebuild; the test details do not mention `walk_cut`), whether the unload request queues behind a running load (finding 2), whether `CREATE_NO_WINDOW` keeps the reaper alive when the console is closed, whether a full pids limit makes `docker exec` fail, whether Ollama accepts `draft_num_predict` or `logprobs` as the scripts send them, the Job Object structures (`winjob.py` was not read this time).
- All measurement statements (speeds, memory figures, the evening of 2026-12-09, "gone after 0.6 s", "2 MB of host RAM", the 104 loads), `docs/LAB-NOTEBOOK.md`, `bench/results/*` content beyond running `report_table` on it, `escape_tests.py`, `toolhelper.py`, `tools.py`, `loop.py` beyond the lines cited.
- Python-on-Windows behaviour that I relied on from knowledge: `Thread.join` / `Lock.acquire` and Ctrl+C, `subprocess.run` after a timeout, cp1252 decoding.

Done that the brief did not list (disclosure):
- I ran `docker --version` once, by mistake, inside a longer shell line, with its output thrown away. It starts no container and loads nothing; the brief lists `docker` as a command not to run, so it is recorded here.
- I imported `bench/neartie.py` and `bench/hardkill.py` as modules in a throwaway snippet to check that their imports and names resolve (their `main()` was not called), and ran `neartie.compare` on made-up data. I also ran `DockerSandbox.export_tar` against stand-in scripts (a `.cmd` that sleeps and one that writes 1 MiB every 1.5 s), passed as the "docker" program; no real Docker was involved.
- Running pytest in the project folder may have written `__pycache__` folders there (it did the same for the author); nothing else was written in the project folder except this report.
