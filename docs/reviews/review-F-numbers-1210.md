# Review F: numbers written on 2026-12-10

Checker: independent recompute from raw data files. The notebook and PROGRESS text were used only as the list of claims to test. No model, server, container, Docker, Ollama, WSL or nvidia-smi was touched, and the GPU job was not disturbed.
Scripts: `C:\Users\Owner\AppData\Local\Temp\claude\s\090523738573\scratchpad\review-f\` (`e02c_e09b.py`, `e09b.py`).

## Summary

- Mismatches (document says a value the data does not give, after rounding): **1** (M1, the prompt token count).
- Claims in words that the data contradicts: **0**.
- Matched: **about 69** (approximate tally; each table cell, prose number and log claim was checked).
- Not checkable from files: **11** (listed below).
- Caveats where the data supports the number but the wording needs a note: **3** (see "Caveats").

## MISMATCH

| # | Section | Document says | Data says | Source |
|---|---|---|---|---|
| M1 | E09b, "Run in full on 2026-12-10" (line 804 of LAB-NOTEBOOK.md) | "3,152-token prompt" | Every one of the 40 trial records has `prompt_tokens` = 3150. The header `spec.prompt` is `prompts/long.txt`, so the count is from the server. Off by 2 tokens. (The same "3,152" appears at line 646 and in the 2026-12-09 E09b text at line 778; those refer to other runs and I did not check them.) | `bench/results/e09b-confirm-reading-20261210-003753.jsonl`, `prompt_tokens` on all `kind: trial` rows |

Everything in the E02c controls table, the E09b full-run table and prose, the E10 table and the E11 smoke-run paragraph reproduces from the raw files, under the definitions in `bench/neartie.py` (`compare()`) and `paddock/bench.py` (`report_table`, `_stat`, warm-up = first request after each load).

## Caveats (data supports the number; wording needs a note)

| # | Section | Document says | Data says | Source |
|---|---|---|---|---|
| C1 | E02c, layer counts | "23 with drafting at either depth" | The final `set ngl_per_device` lines for both drafting arms give n_part=23 (draft-2 and draft-4). The first such line in each drafting log gives n_part=24, then 23, then 22 (the `_high` line), then 23 again (UP and GATE). The draft-0 arms give 22 on every `set ngl_per_device` line, and the margin arm gives 21 on every one. So 23 is the settled value, not the first one. | `bench/results/e02c-neartie-20261210-003340.draft-2.server.log`, `...draft-4.server.log`, lines 124 to 150 |
| C2 | E11, cache-off quote | Quoted as "prompt cache is disabled - use --cache-ram N to enable it" | The log line has backticks around `--cache-ram N`. Wording only; the text otherwise matches exactly. | `runs/20261210-003018-cache-off/server.log` line 422 |
| C3 | E10 table, "Your own Ollama: no model loaded" | "no model loaded" during the run | The JSON has `tray_models` only for "before" and "after" (both empty). The "during" block has no `tray_models` field, so this cell is not in the file. Not contradicted. | `bench/results/e10-hardkill-20261210-003243.json` |

Rounding edge cases (both round the way the notebook does, so they are not counted as mismatches): E09b depth-2 wait "3.4 s" (median 3.35 s, exact halfway); E09b depth-2 free RAM "7,614" (median 7,614.5 MB, exact halfway).

## MISMATCH claims

Only M1 (top of this report). No other value differs from the data after rounding.

## Matched, by section

**E02c, "The controls (2026-12-10)"** (`bench/results/e02c-neartie-20261210-003340.json`, `compare()` from `bench/neartie.py`, applied to `draft-0` as base)
- Same tokens until (fork): depth 2 token 10; depth 4 token 10; drafting off a second time, the end (all 48); margin 640 token 10. Matched.
- Largest shift, positions 1 to 10 (points): depth 2 7.2; depth 4 10.6; repeat 0.0; margin 8.2. Matched.
- Positions shifted by more than 1 point: depth 2 4; depth 4 4; repeat 0; margin 4. Matched.
- Layer counts: draft-0 22 (both loads); margin 21; drafting 23 (final lines; see C1).
- Prose: 8.2 (margin), 7.2 (depth 2), 10.6 (depth 4). Matched.
- Prose "wrote ` Detailed`" for the margin arm at token 10: matched (margin wrote ' Detailed').
- Prose "the repeat gave the same 48 tokens with the same probabilities": matched (0.0 shift, fork none).
- Prose "five model loads, none crashed": 5 server logs, 0 `CUDA error` lines in each. Matched.

**E09b, "Run in full on 2026-12-10"** (`bench/results/e09b-confirm-reading-20261210-003753.jsonl`, `report_table` rules: median [lowest-highest] over counted trials, warm-ups excluded)
- Reading speed (prompt tok/s, counted):
  - shipped 966 [959-974] (966.0; 959.4; 974.0). Matched.
  - depth 2 969 [954-973] (968.55; 954.3; 973.3). Matched.
  - batch 1,024 1,356 [1,348-1,362] (1356.2; 1347.7; 1362.2). Matched.
  - batch 2,048 1,810 [1,779-1,821] (1809.7; 1779.1; 1821.3). Matched.
- "vs shipped": depth 2 "same" (+0.3%); batch 1,024 +40% (+40.4%); batch 2,048 +87% (+87.3%). Matched.
- Wait before the first word (median of `ttft_ms`/1000): 3.4 s, 3.4 s (3.35), 2.4 s, 1.8 s (1.83). Matched.
- Free RAM median (MB): 7,566; 7,614 (7,614.5); 7,272 (7,271.5); 6,675. Matched.
- Prose "1.87 times as fast as the shipped 512": 1809.7 / 966.0 = 1.873. Matched.
- Prose "about 300 MB for 1,024": 7,566 − 7,272 = 294. Matched.
- Prose "about 900 MB for 2,048": 7,566 − 6,675 = 891. Matched.
- Prose "480 to 632 tok/s on the first request, against 954 to 1,821 afterwards": warm-ups 480.1 to 632.0; counted 954.3 to 1,821.3. Matched.
- Prose "None of the 8 loads failed": 0 `arm_failed` records; 8 server logs; 0 `CUDA error` lines in any log. The grep hit "failed" in all 8 logs is a benign ROCm probe ("no ROCm-capable device"), not a load failure. Matched.
- Prose "8 counted trials per arm": 8 counted per arm (blocks 0 and 7 for shipped; 1 and 6 for depth 2; 2 and 5 for batch 1,024; 3 and 4 for batch 2,048; 4 counted per block). Matched.
- Prose "8 blocks": 8 blocks, one warm-up (load) each. Matched.
- Prose "32,768 context": `num_ctx` 32768 in the header. Matched. (The "3,152-token prompt" in this paragraph is the mismatch M1 above.)

**E10, table and prose** (`bench/results/e10-hardkill-20261210-003243.json`)
- Sandbox container gone 0.9 s after the kill: `gone_after_s` = 0.9. Matched.
- Private model server gone 0.9 s: 0.9. Matched.
- Model GPU memory: during 11,336 MiB (`during.vram_used_mb` 11336); before 862; after 862; "gone" 0.0. Matched.
- GPU lock: held during (`lock_free` false), free at 0.0. Matched.
- Wait before kill 10 s and limit 90 s. Matched.
- Prose "all four gone within about two seconds": max 0.9 s. Matched.

**E11, paragraph "Tried on 2026-12-10"** (`runs/20261210-003018-cache-off/`, `runs/20261210-001417-smoke3/`)
- "The run itself was clean: 3 turns": `turns` length 3 in cache-off summary. Matched.
- "the right answer": summary says it printed 5050 = sum 1 to 100. Matched.
- "no alarm": `watchdog_alarm` "" and `watchdog_later_alarms` []. Matched.
- Log line "prompt cache is enabled, size limit: 8192 MiB" (smoke3 server.log line 421). Matched.
- Log line "prompt cache is disabled - use --cache-ram N to enable it" (cache-off server.log line 422). Matched apart from backticks (C2).

**PROGRESS.md, paragraph "2026-12-10, 00:14: one smoke run"** (`runs/20261210-001417-smoke3/summary.json`)
- "finished" in 3 steps: `reason` "finished", `steps` 3. Matched.
- 8.3 s of work: `wall_s` 8.3. Matched.
- 181 tokens: `gen_tokens` 181 (65 + 34 + 82). Matched.
- 37 to 44 tokens a second: `gen_tps` 37.41 to 43.66. Matched.
- No tool errors: `tool_errors` 0. Matched.
- No watchdog alarm: `watchdog_alarm` "". Matched.
- Nothing wrong at tear-down: `teardown_problems` []. Matched.
- GPU memory back to 852 MiB: `gpu_after.vram_after_mb` 852. Matched.
- Lowest room seen 32,456 MB: `watchdog_worst.min_free_commit_mb` 32456. Matched.
- "no sandbox left behind": `teardown_problems` [] and `changes.left_in_sandbox` []. Matched (the sandbox container itself is not in the summary; the teardown field is the evidence).

## Not checkable from files

1. PROGRESS: commit limit "42,392 MB" before the page-file change (read live from Windows).
2. PROGRESS: commit limit "72,653 MB" after the change (live read).
3. PROGRESS: "56,230 MB of room" from `python -m paddock doctor` output (not in a file).
4. PROGRESS: "40,000 MB" page file and the restart (owner's action, not in a file).
5. PROGRESS: "model server committed 22,454 MB at its peak". The number does not appear in the smoke-run summary or log. A search of `runs/20261210-001417-smoke3/` and `bench/results/` found only an unrelated hex address in an E04 log.
6. PROGRESS: "no new crash dump" (would be in `%LOCALAPPDATA%\CrashDumps`, not in these files).
7. PROGRESS: "WSL and Docker Desktop both running" during the smoke run (not in the summary).
8. E09b prose: "one new source file" written and "four short status commands" run during the run (a behaviour claim, not in the data).
9. E10 table: private model server "port 11435" (not in the JSON).
10. E10 prose: "one pass takes up to about a second" (a property of the script's timing; not in the data).
11. E10 "Your own Ollama ... no model loaded" during the run (see C3).

## Not reviewed

- E11 "The consequence" paragraph (17,700 MB and 26,000 MB), outside the scope listed for this review.
- The E02c prose before "### The controls", outside the listed scope.
