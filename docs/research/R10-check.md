# R10 fact-check

Checked 2026-12-11 against master of ggml-org/llama.cpp and ollama/ollama, the cited pages, and local `nvidia-smi --help-query-gpu` (driver 610.88). Nothing was run except reading. Of 46 claims: 33 confirmed, 5 wrong, 4 not in source, 2 unreachable-or-unconfirmable, 1 uncited, 1 does not exist. The wrong ones: the Ollama description is out of date on master; the arXiv ID for the thermal-gate study is swapped; the "median/P99 over 100 passes" paper claim is not in the cited paper; the `Speed` unit note is wrong (Microsoft says nanoseconds); the `-fitc` default differs between tools (4096 vs 0). The moe-cache-tune.py section is accurate throughout. One omission: Strata has a BENCHMARK_PROTOCOL.md and COMMUNITY_BENCHMARKS.md that do exist.

## Table

| Claim | Status | Note or correction | Source |
|---|---|---|---|
| fit-params README: 61807 MiB needed vs 24077 MiB free, RTX 4090, 1024 MiB margin | confirmed | Exact figures in the README | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/fit-params/README.md |
| Context reduced first (40960 to 4096); dense weights on device; rest spread, overflow to system memory; output `-c -ngl -ot` | confirmed | README log lines match | same |
| `-fitt` default 1024 MiB per the issue | confirmed | Issue #18390 help text "default: 1024"; master `common/common.h:515` and `common/arg.cpp:2904` | https://github.com/ggml-org/llama.cpp/issues/18390 |
| llama-bench lists `-fitt` as "off" | confirmed | `bench.md` line 37 | llama-bench README |
| `-fitc` default 4096 per man page | confirmed, with caveat | 4096 for llama-server (`common.h:512`, server README line 91). llama-bench README says default 0 | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md |
| Function names `llama_params_fit`, `llama_params_fit_impl` seen only in logs; paths not found | wrong (stale) | On master the code is `common_params_fit_impl` in `common/fit.cpp` (line 264; the entry is declared in `common/common.h` near line 1054). The log prefix is `__func__`, so current logs say `common_params_fit_impl`. The older names appear only in the README log and in a comment at `common/fit.cpp:18`. See Gaps settled | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/common/fit.cpp |
| Discussion: user fully controls or program does, no partial mix | confirmed | "wholly under user control or wholly under program control" | https://github.com/ggml-org/llama.cpp/discussions/18049 |
| Discussion: 1024 MiB default leaves VRAM idle because tensors can be several GB | confirmed, nuance | Text ties waste to tensor size ("some amount of waste is inevitable"), not directly to the margin. The report was cited via a mirror that no longer resolves (gh.r-mj.com ENOTFOUND); github.com URL works | same |
| markaicode guide: `--fit` on by default | confirmed | Page says so; also confirmed against official source: `common/common.h:510` `fit_params = true`, server README line 89 "default: 'on'" | https://markaicode.com/errors/llamacpp-not-working-fix/ |
| "Official server README on `--fit` default not found" | settled | Present at `tools/server/README.md` lines 89-91 | server README |
| moe-cache-tune.py picks `--moe-cache-mib` and `--moe-cache-cpu-share` | confirmed | `moe.py` line ~528 and usage text | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/scripts/moe-cache-tune.py |
| Does not use llama-bench | confirmed | No occurrence of "llama-bench" in the script | same |
| Small size 10% of expert size, multiple of 64 MiB | confirmed | `rnd()` and `small = rnd(0.10 * expert_mib(...))` | same |
| Large size up to 30% of host expert memory, limited by free device memory | confirmed | `large = rnd(min(0.30*host, room))`; room = free - used - 512 MiB | same |
| Replay tries 5 to 50% of host expert memory plus full-fit size | confirmed | factors 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, plus small, large, full | same |
| Calibration shares 0.0, 0.5, 0.95; replay 0.0, 0.5, 0.8, 0.9, 0.95, 0.98 | confirmed | `CALIB_SHARES`, `SHARES` | same |
| Six calibration servers, `-lv 4`, env `LLAMA_MOE_CACHE_TRACE`, `/health` polling | confirmed | `n = 2*len(CALIB_SHARES)` = 6 | same |
| First run 2048 tokens, rest 512; two `/completion` generations, `cache_prompt` false, `ignore_eos` true | confirmed | `N_FIRST`, `N_CALIB`; the `/completion` body | same |
| Warm-up: reads mmap'd files once when load mode auto/mmap/mmap+mlock | confirmed | `warm()` reads in 64 MiB chunks | same |
| Second generation repeated once if more than 1.5x slower; further repeats not found | confirmed | `attempt == 1` ends the loop; max one repeat | same |
| Least-squares fit of base/upload/CPU/split/overlap; fallback without overlap | confirmed (not re-derived) | `fit(runs)` returns `m, errs, ok`; fallback not traced line by line | same |
| Replay skips first half of tokens; picks lowest share within 5% of fastest | confirmed | `skip = trace_tokens//2`; `<= 1.05*min(ms)` | same |
| Stops with an error if fit error exceeds 10% | confirmed | `> 0.10` check, runs after tables print | same |
| Assumes `-m`, experts in host memory, free memory in log, idle machine, CTRL_BREAK on Windows | confirmed | Error exits and `STOP_SIGNAL` | same |
| Writes `command.txt`, `run-{mib}-{share}.log/.trace/.json`; reuses runs; clears folder on command change; `--max-mib`, `--markdown` | confirmed | Default `--out moe-cache-tune` | same |
| PR #30966 | confirmed | Exists; touches `docs/moe-cache.md`, `common/arg.cpp`, ggml-backend.cpp etc. | https://github.com/ggml-org/llama.cpp/pull/30966 |
| Ollama scheduler/estimator in `llm/memory.go` and `server/sched.go` | wrong for master | Exists in v0.9.0 only (`llm/memory.go:74` `EstimateGPULayers`; `server/sched.go:901` calls it). On main there is no `llm/memory.go`; `server/sched.go:564` `load()` calls `llama.Load` (line 690) and fit is delegated to llama-server `--fit` via `llm/llama_server.go` (`LLAMA_ARG_FIT_TARGET`, lines 85, 798-817) | https://raw.githubusercontent.com/ollama/ollama/v0.9.0/llm/memory.go |
| v0.9.0 `EstimateGPULayers(gpus, f, projectors, opts, numParallel) MemoryEstimate`; scheduler calls `llm.LoadModel` | confirmed | Signature at line 74; `llm.LoadModel` at sched.go:194 | same |
| "GitHub raw path returned 404" for Ollama memory.go | wrong | `v0.9.0` raw URL returns 200 now (the 404 was for a path that no longer exists on main) | https://raw.githubusercontent.com/ollama/ollama/v0.9.0/llm/memory.go |
| Ollama blog: new engine measures memory exactly vs estimation | confirmed | "measure the exact amount of memory required compared to an estimation in previous versions" | https://ollama.com/blog/new-model-scheduling |
| LM Studio v0.3.14 "Limit Model Offload to Dedicated GPU Memory", CUDA-only | confirmed | "Currently CUDA Only" | https://lmstudio.ai/blog/lmstudio-v0.3.14 |
| LM Studio bug 2138: memory estimate split into weights and context; warning from `common_fit_params` | not in source | Page shows only the warning "failed to fit params to free device memory: n_gpu_layers already set by user to 999999, abort" (AMD RX 9060 XT, LM Studio 0.4.18). No weights/context split, no `common_fit_params` name | https://github.com/lmstudio-ai/lmstudio-bug-tracker/issues/2138 |
| Strata `--calibrate` keeps a setting only if more than 3% faster | confirmed | DETAILS.md line 150-152; Ryzen 5 7600 + RTX 5070 | https://raw.githubusercontent.com/Niko1221/Strata/main/docs/DETAILS.md |
| Strata setup flags list (`--vram-reserve-mib`, `--resident-budget-gib`, `--ram-keep-gib`, `--kv`, etc.) | confirmed | All appear; `--kv int8` appears once | same |
| Strata fetch truncated at 100,000 of 213,466 chars | confirmed | Full file is 213,510 bytes; read in full here | same |
| `strata bench`, `tools/strata_bench.py`, `COMMUNITY_BENCHMARKS` "not found" | wrong (incomplete) | No "strata bench" command in DETAILS.md. But `docs/BENCHMARK_PROTOCOL.md` and `docs/COMMUNITY_BENCHMARKS.md` exist (raw URLs return 200), and `tools/bench`, `tools/bench.sh`, `tools/BENCH.bat` exist. `strata_bench.py` is in `docs/bench-results/*/` dirs, not `tools/` | https://github.com/Niko1221/Strata (tree) |
| KTransformers Apache-2.0; "Heterogeneous expert placement (hot experts on GPU, cold experts on CPU)" | confirmed | README line 93; licence Apache-2.0 via GitHub API | https://github.com/kvcache-ai/ktransformers |
| llama-bench defaults (`-r` 5, `-p` 512, `-n` 128, `-d` 0, `-b` 2048, `-ub` 512, `-ctk/-ctv` f16, `-ngl` -1, `-ncmoe` 0, `-sm` layer, `-fa` auto) | confirmed | README lines 28-70 | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/llama-bench/README.md |
| Output formats, `-oe`, avg_ns/stddev_ns, samples_ns/samples_ts, tokenization/sampling excluded, `test_time` | confirmed | Lines 31-32, 101, 265-271 | same |
| llama-bench warm-up "default behaviour not described" | settled | Default runs a warm-up unless `--no-warmup` (`tools/llama-bench/llama-bench.cpp:2402-2403`) | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/llama-bench/llama-bench.cpp |
| LocalScore Apache-2.0; PP, TG, TTFT; score 1000 excellent / 250 passable; single GPU | confirmed | README lines 25-38, 146-148 | https://github.com/cjpais/LocalScore |
| LocalScore platforms CPU/NVIDIA/AMD/Apple Silicon (Mozilla page) | not in source | Mozilla page lists no platforms and gives no units. README supports the metrics; platform list not re-verified | https://builders.mozilla.org/announcing-localscore/ |
| MLPerf Client v1.0 models and backends | unreachable on cited page | Cited page now documents v2.5 and does not mention v1.0 models. Press coverage confirms v1.0 added Llama 2 7B Chat, Llama 3.1 8B, Phi 3.5 Mini; ONNX Runtime, OpenVINO, llama.cpp (Metal/CUDA, experimental in 1.0) | https://www.hpcwire.com/aiwire/2025/07/30/mlcommons-releases-mlperf-client-v1-0-a-new-standard-for-ai-pc-and-client-llm-benchmarking/ |
| nvidia-smi fields `driver_version`, `memory.total`, `pcie.link.gen.current` (may drop when idle) | confirmed | Local `nvidia-smi --help-query-gpu`: all listed; gen.current "may be reduced when the GPU is not in use. Deprecated, use pcie.link.gen.gpucurrent" | local help output, driver 610.88 |
| `pcie.link.width.current` not confirmed | settled: exists | See Gaps settled | local help output |
| NVML `nvmlDeviceGetCurrPcieLinkGeneration`, `nvmlDeviceGetPcieLinkMaxSpeed` exist | confirmed | Both in R535 NVML device queries; `nvmlDeviceGetCurrPcieLinkWidth` also exists | https://docs.nvidia.com/deploy/archive/R535/nvml-api/group__nvmlDeviceQueries.html |
| Win32_PhysicalMemory `ConfiguredClockSpeed` MHz, 0 if unknown | confirmed | Exact wording | https://learn.microsoft.com/windows/win32/cimwin32prov/win32-physicalmemory |
| `Speed` has a conflicting unit; "prefer Microsoft's docs" | wrong, needs care | Microsoft documents `Speed` in nanoseconds (SMBIOS "Speed"), yet real systems report MHz-like values; the report gives no unit. Use `ConfiguredClockSpeed` | same |
| sysfs `thread_siblings_list` (unverified) | confirmed | Linux `Documentation/admin-guide/cputopology.rst` line 65 documents it (`thread_siblings` is the deprecated name for the mask form) | https://raw.githubusercontent.com/torvalds/linux/master/Documentation/admin-guide/cputopology.rst |
| STREAM licence: free use/redistribution; "STREAM" results need Run Rules; modified code labelled "tuned" | confirmed | LICENSE.txt items 1-3 read directly | https://www.cs.virginia.edu/~mccalpin/stream/FTP/Code/LICENSE.txt |
| Intel memory-bandwidth-benchmarks discontinued | confirmed | README opens "DISCONTINUATION OF PROJECT"; repo archived | https://github.com/intel/memory-bandwidth-benchmarks |
| nvbandwidth: memcpy host/device and device/device, `_ce`/`_sm`, `-F` text/json/perf, `-l`; MSVC 2019+ on Windows | confirmed | README lines 9-35 | https://raw.githubusercontent.com/NVIDIA/nvbandwidth/main/README.md |
| nvbandwidth README names no licence; Gitee mirror says Apache-2.0 | confirmed, settled | README silent, but the repo LICENSE is Apache 2.0 (GitHub API `Apache-2.0`) | https://github.com/NVIDIA/nvbandwidth/blob/main/LICENSE |
| CUDA `bandwidthTest` licence and Windows | uncited / does not exist | `Samples/1_Utilities/bandwidthTest` is not in NVIDIA/cuda-samples master (404, no match in tree). Repo licence is BSD-3-Clause style ("Redistribution and use in source and binary forms"); API reports NOASSERTION | https://github.com/NVIDIA/cuda-samples |
| arXiv 2605.00519: two untimed generation passes before each run | confirmed | "two untimed generation cycles ... GPU clock speeds have stabilized"; the same paper also reports "the average of three consecutive timed runs" | https://arxiv.org/abs/2605.00519 |
| arXiv 2604.24785: temp change under 2 C over 60 s, 10 min equilibration, one discarded warm-up, 20 iterations | wrong | Those details are in **2603.23640** (RTX 4050 / phones study). 2604.24785 has only a single warm-up request to load the model | https://arxiv.org/abs/2603.23640 |
| arXiv 2610.09778: 30 s warm-up excluded from timing | confirmed | "Each run begins with a 30-second warm-up period that is excluded from the measurement window" | https://arxiv.org/abs/2610.09778 |
| arXiv 2603.23640: median with P99 over 100 passes | not in source | Paper uses 20 iterations; no median/P99/100-pass text found. "Average of three timed runs" is from 2605.00519 | https://arxiv.org/abs/2603.23640 |
| IETF draft on LLM benchmarking methodology, work in progress | confirmed | draft-gaikwad-llm-benchmarking-methodology-01, individual submission, expires 10 Feb 2027 | https://datatracker.ietf.org/doc/html/draft-gaikwad-llm-benchmarking-methodology |
| Dell page for nvidia-smi fields | not in source (not rechecked) | Not fetched; the NVIDIA docs page describes the fields only generically. Local help is the better citation | n/a |
| Recommendations in section 4 | uncited | Labelled by the writer as suggestions | n/a |

## Gaps settled

- **llama.cpp fit logic path.** `common/fit.cpp` (`common_params_fit_impl`, defined around line 264), with the entry declared near `common/common.h:1054`. Defaults: `common/common.h:510` `fit_params = true`, `:512` `fit_params_min_ctx = 4096`, `:515` `fit_params_target` 1024 MiB per device. Flag parsing: `common/arg.cpp` lines 2876 (`--fit`), 2904 (`-fitt`), 2929 (`-fitc`). Note the README and issues still show the older `llama_params_fit_impl` log prefix.
- **Ollama memory estimate.** In v0.9.0 it is `llm/memory.go:74` `EstimateGPULayers`, called at `server/sched.go:901`. On main that file is gone; `server/sched.go:690` calls `llama.Load` and `llm/llama_server.go` (lines 85, 798-817) passes a fit target to llama-server via `LLAMA_ARG_FIT_TARGET`. So the Ollama and llama.cpp fit logic are now largely the same code.
- **`pcie.link.width.current`.** Exists. Local `nvidia-smi --help-query-gpu` lists `pcie.link.width.current` and `pcie.link.width.max`; also `pcie.link.gen.gpucurrent`, `.gpumax`, `.hostmax`. NVML has `nvmlDeviceGetCurrPcieLinkWidth`.
- **Server `--fit` defaults.** On by default, margin 1024 MiB, min ctx 4096 (`tools/server/README.md` lines 89-91).
- **llama-bench warm-up default.** On, skipped only by `--no-warmup` (`llama-bench.cpp:2402`).
- **sysfs.** `thread_siblings_list` documented in kernel `cputopology.rst`.
- **nvbandwidth licence.** Apache-2.0 (repo LICENSE).
- **Strata.** Benchmark protocol and community results docs exist at `docs/BENCHMARK_PROTOCOL.md` and `docs/COMMUNITY_BENCHMARKS.md`; no `strata bench` command appears in DETAILS.md.
