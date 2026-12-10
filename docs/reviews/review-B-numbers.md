# Review B: numbers in LAB-NOTEBOOK.md

Checker: independent recompute from raw data (no notebook output used as truth, no model, server, container or GPU touched).
Scripts: `C:\Users\Owner\AppData\Local\Temp\claude\s\615197121398\scratchpad\verify-numbers\` (tab.py, fields.py, blocks.py, logs.py, dumps.py).

## Summary

- Claims checked: about 190 (each table cell, percentage, count, time, size, log value, load-crash tally, E11 figure and conclusion sentence). This is an approximate tally, not an exact one.
- Match: about 175.
- Do not match or are unsupported: 13 (2 are method-level, see M1 and M2; the rest are table or text values).
- Cannot be checked from the files: 10 items (listed below).

The core speed tables (E01, E02, E02b, E02c, E04, E05, E06, E07, E08, E09a, E09b) reproduce from the raw JSONL, using the notebook's median and range rule and the notebook's own percentages. The layer counts, command-line flags, GPU memory figures, load-crash tallies (20 of 104), and the Windows event log entries also reproduce.

The main problems are in the method and reasoning, not in the arithmetic: the notebook assumes that every arm writes the same text, and the data shows that it does not for most experiments. That assumption also undermines the E06 decision paragraph.

## MISMATCH or UNSUPPORTED claims

| # | Section | Notebook says | I computed | How |
|---|---|---|---|---|
| M1 | Method, "One thing changes at a time" | "every arm then writes the same words" | Identical text across arms only in E01 (1 text for 6 arms) and E08 (1 text for 2 arms). E02 prose and code: 5 different texts for 5 arms. E04: 4 texts for 4 arms. E05: 3 texts for 3 arms. E06: 3 texts for 3 arms. E09a: 4 texts for 4 arms. Each arm is internally consistent; arms differ from each other. | `text_sha` per arm and across all arms in each `*.jsonl` (trial rows, warm-ups included) |
| M2 | E06, "Decision" paragraph | "Thread count, batch size and memory margin change how fast the same arithmetic is done." | Batch size changes the output: E09a's batch-1024 and batch-2048 arms each wrote a text different from shipped and from draft-2. Memory margin changes the output: E05 wrote 3 different texts for 1024, 640 and 256 MiB. Context size also changes output (E04). The notebook's own E02b rule would therefore apply to these settings too. | Same as M1 |
| M3 | E05 results, text under table | "returned 17,592,181,862,148 MiB 'in use' for every sample of that arm" | The six counted samples are 17,592,181,862,147 (twice), 148, 151, 156 and 134. The warm-up is 146. Near-constant, but not every sample is 148. | `vram_used_mb` in `e05-vram-margin-20261209-202558.jsonl`, 256 MiB arm |
| M4 | Method, E03 | "3 conversations per block, 2 blocks per arm" | One block per arm in the file. Fixed-start: warm-up plus 2 counted conversations. Changing-start: warm-up plus 1 counted conversation (its first attempt crashed; retry 1r is the only block present). | `trial` rows by `arm`, `trial` and `warmup` in `e03-prefix-cache-20261209-200854.jsonl`; `arm_failed` event |
| M5 | E03 results | "The ranges were tight (for example 6.1 [6.1-6.1])" | Changing-start rows are n=1, so their range is zero by construction. The table cannot show tightness. Fixed-start values (n=2) match the table. | Same file |
| M6 | E03 "What it means" and E09b text | "a changing start the whole history is read again ... at roughly 540 tokens per second"; E09b repeats "E03 measured only about 540 tok/s" | Counted changing-start reading speed: 405.7, 466.7, 479.6, 536.9, 524.6, 544.9 tok/s. Median 502.1, mean 493.0. The 540 figure is the top of the range. At 502 tok/s the "12,000 tokens ... about 22 s" figure becomes about 24 s. | `prompt_tps` for counted `changing-start` rows |
| M7 | E06 table, "vs 16-bit" for 8-bit | "+5%" | 50.42 / 47.76 = +5.6%, which rounds to +6%. (4-bit +11.1% matches.) | Medians of `gen_tps`, counted trials |
| M8 | E07 "What held and what did not" | "writing speed ... (the ranges run from 44 to 60 tok/s)" | Lowest 44.4, highest 60.6. Rounded: 44 to 61. | `gen_tps`, all four batch arms, counted |
| M9 | E09b, "first request" paragraph | "against 980 to 1,390 afterwards" | Lowest counted reading speed is 976.2 (rounds to 976), highest 1390.4. | `prompt_tps`, counted E09b rows |
| M10 | E11, "Source 1" paragraph | "about 26,000 to 27,700 MB (the limit minus the RAM)" | Limit minus 32,653 MB RAM at the 10 dump moments: 25,852 to 27,681 MB. Rounded: 25,900 to 27,700. | `commit_limit` minus `phys_RAM` from each dump's SystemMemoryInfoStream (type 21) |
| M11 | E11, "Crash dumps" paragraph | "2.5 GB of llama-server.exe.*.dmp files" | Ten files of 259.7 to 259.8 million bytes each: 2.60 GB decimal, 2.42 GiB. "248 MB" each matches 247.8 MiB. The unit is ambiguous. | `dir` of `%LOCALAPPDATA%\CrashDumps` |
| M12 | E00, results table | "30 of 30 attacks contained" | `sandbox/escape-report.json` has 33 checks, all `pass: true`. 30 is the count excluding three baseline property checks (user-not-root, no-capabilities, no-setuid-files). Consistent only with that reading, which the notebook does not state. | Count of `results` entries |
| M13 | E02c, table heading | "the ten positions that all three runs share" | Tokens are shared only for positions 1 to 9. Position 10 is the fork: the context is shared, the choice is not. Wording only. | `e02c-neartie-20261209-205134.json`, token keys per depth |

Two smaller points I did not count as mismatches:

- E02 acceptance table, "2nd position 36%": the prose depth-4 value is 36.8% (37%), the depth-2 value is 35.5% (36%). The table mixes depths; the rounding is acceptable.
- E02 "On code 2 is ahead, and only just": the code ranges for depth 2 [57.6-60.5] and depth 1 [54.5-58.7] overlap, so by the rule they are not different. The notebook hedges this and says "not decided", so no correction is needed beyond keeping it out of any conclusion.

## Could not check

1. **E00 control, "9 of 9 weaknesses detected"** and the list of what the control saw (root, eth0, host Ollama reachable): no control output file is in `sandbox/` or `bench/`.
2. **E02 acceptance, prose depth 4, "4th position about 0%"**: the depth-4 prose log lists only three positions (75.2, 36.8, 5.1%). Code 4th position (2.1%) matches.
3. **E02 "about 1.0 s per request at depth 4 against 0.5 s at depth 2"**: I read the `dur` field of the server statistics line as cumulative draft time over the 4 requests of that load (3,965 ms and 2,053 ms). That gives about 1.0 s and 0.5 s per request. This relies on my reading of the field, so treat it as checked under that reading.
4. **E03 "first real run" numbers** (turn 2: 1,441 prompt tokens, 1,418 cached; turn 3: 1,501 and 1,474): not in `bench/results/`; not in any file I opened.
5. **E02c "first real run, E02c | 4 loads"** in the load-crash table: `bench/results/` has 3 E02c server logs. The fourth load is outside the bench folder. The total of 104 loads depends on it.
6. **E10 "GPU memory back at 884 MiB"**: no file records it.
7. **E11 "ten minutes after everything was stopped": 24,800 MB committed, 42,400 MB limit, 17,600 MB room, 19,200 MB RAM available, and "back at 9,740 MB"**: no file contains these; the ten dumps are all from the crash moments.
8. **E11 "Windows' own crash records ... list exactly the same 20, to the second"**: the event log has exactly 20 `llama-server.exe` id 1000 entries on 2026-12-09, and the first crash (19:48:43), the second (20:10:11), and the shadow-copy records (20:10:12, Volsnap ids 6 and 25) match exactly. Matching each of the other 18 crashes to the second was not done; the last log line of each failing load is 2 to 6 s later, which is not a crash-time record.
9. **E11 "Free RAM as low as 2,134 MB (in E03, at 20:10)"**: the value 2,134 is in the file; the 20:10 time was not matched to a row.
10. **E11 harness thresholds** ("refuses to load unless 14,500 MB RAM and 26,000 MB commit room", "stopped under 3,000 MB"): these are configuration, not data. I did not read the code.

## Sections checked

- Machine, Method (text identity: M1), Facts from the model server's log (command line, 11,106 MiB free, 18,723 MiB needed, 10,017 MiB used and 1,088 MiB free, 23 overflowing layers, 364 MiB per layer from the model_vram_bytes differences, 271 MiB context, 10,986 MiB lazy table, flash attention, 12 threads, depth 4, prompt cache 8192 MiB)
- E00 (escape-report counts; control not checked)
- E01 (all table cells, percentages, the 12-thread vs default A/A gap of 4.2%, the 32 to 37 vs 38 to 39 block drift, one crash in seven loads, the `-t N` manipulation check)
- E02 (all cells and percentages for prose and code, the held/wrong list, acceptance counters, 1,864/548 (29%), 964/536 (56%), 22 vs 23 CPU layers, the depth flags)
- E02b (36, 36 and 126 character common prefixes, the shared openings and continuations, four runs per arm, identical text within each arm)
- E02c (all 9 probabilities at the fork, the 1.1-point gap, the 10 positions of shifts, 1.4, 0.2, 0.5, 1.6, 3.5, 7.2, 4.4, 2.9 and 10.6)
- E03 (all 12 waits, all cached counts, prompt token counts for the fixed arm, RAM 3,625 to 2,134 in 12 requests, the "twelve requests" arithmetic, the 22 s and 15 minute scaling)
- E04 (all cells, layer counts 23/24/25/27, the 10% and 22% losses, 3-trial arms)
- E05 (all cells, 364 MiB per layer, 728 MiB for 2 layers, layer counts 23/22/21, the +5% at 256, the meter reading M3)
- E06 (all cells, the +5% and +11%, layer counts 25/24/23, the 375 and 575 MiB cache savings (sums of all `llama_kv_cache` lines: 880, 505 and 305 MiB), M2)
- E07 (all cells including the 4.9, 3.2, 2.3 and 1.8 s waits, the +86%, layer counts 23/24/24/25, 3-trial shipped arm, M8)
- E08 (load times 17.4 and 17.6 s, free RAM 9,377 and 3,252, 11,255 MiB, the `--load-mode none` manipulation check)
- Price list (one layer 364 MiB, context 200/600/1,400, drafting 1 layer, batch 1 layer, margin 768 MiB and 2 layers)
- E09a (all cells, +36%, +33%, +33%, lowest free RAM 7,990, 8,081, 7,793, 7,171, four crashes, twelve loads, no block lost)
- E09b (all cells, +40%, first-request speeds 498, 501, 563 tok/s, three blocks, 2,048 not run, M9, six loads with two crashes)
- Settings table (the 280 MB and 940 MB RAM costs of batch 1,024 and 2,048 from median free RAM: 8,124 vs 7,843 and 7,183)
- Load-crash table (every row: loads from server log counts, crashes from `arm_failed` events; 20 of 104)
- E11 (dump layouts from minidumpapiset.h, sizes of model server RAM, committed, PC committed, commit limit, RAM available, room, the event-log times and counts)
