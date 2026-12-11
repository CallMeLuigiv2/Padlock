> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R10-check.md`. Where the check disagrees with this text, the check wins.

# R10: Probe and tuning research

Scope: read-only web research for the paddock probe (hardware measurement, model-header planning, short-run tuning, profile.json). Nothing was cloned or run. Facts below come from fetched pages or search snippets; each has a URL. Where a fetch was cut short or a page was missing, that is stated. "Not found" means the research did not find it, not that it does not exist.

## 1. Existing auto-tuners and fit logic

**llama.cpp `--fit` (fit-params).** The fit-params README says the tool reads free memory on each device and projects the model plus context need. Its example: 61807 MiB needed against 24077 MiB free on an RTX 4090, with a 1024 MiB margin kept. If the model does not fit, context is reduced first (40960 to 4096 in the example). Dense weights go on the device first, and the remaining layers are spread across devices, overflowing to system memory. Output is a set of CLI arguments (`-c`, `-ngl`, and `-ot` patterns that send FFN expert tensors to CPU). Source: https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/fit-params/README.md
- Flags: `--fit` (fit on), `-fitt`/`--fit-target` (per-device margin, default 1024 MiB per the issue; llama-bench lists it as "off"), `-fitc`/`--fit-ctx` (minimum context `--fit` may pick, default 4096 per the server man page). Sources: https://manpages.debian.org/unstable/llama.cpp-tools/llama-server.1.en.html , https://github.com/ggml-org/llama.cpp/issues/18390
- Function names seen only in logs: `llama_params_fit`, `llama_params_fit_impl`. Source file paths: not found.
- A discussion on automation says a user either fully controls `--n-gpu-layers` and `--tensor-split` or the program does, with no partial mix. It also says the 1024 MiB default leaves some VRAM idle, because single tensors can be several GB. Source (a mirror): https://gh.r-mj.com/ggml-org/llama.cpp/discussions/18049
- A third-party 2026 guide says `--fit` is on by default in recent builds. Not confirmed against official docs: https://markaicode.com/errors/llamacpp-not-working-fix/
- Official server README section on `--fit` and its default: not found in this research. Check `tools/server/README.md` in the repo.

**llama.cpp `scripts/moe-cache-tune.py`** (PR #30966). Source: https://raw.githubusercontent.com/ggml-org/llama.cpp/master/scripts/moe-cache-tune.py
- Picks `--moe-cache-mib` and `--moe-cache-cpu-share` for a given llama-server command. Does not use llama-bench.
- Varies cache size: a small size (10% of expert size, rounded down to a multiple of 64 MiB) and a large size (up to 30% of host expert memory, limited by free device memory). Replay also tries 5 to 50% of host expert memory plus the full-fit size.
- Varies CPU share: calibration uses 0.0, 0.5, 0.95; replay uses 0.0, 0.5, 0.8, 0.9, 0.95, 0.98.
- Runs six calibration servers (`-lv 4` and an env var `LLAMA_MOE_CACHE_TRACE`, polled through `/health`). First uses 2048 tokens per request, the rest 512. Each server does two `/completion` generations (`cache_prompt` false, `ignore_eos` true).
- Warm-up: before runs it reads mmap'd model files once when load mode is auto, mmap or mmap+mlock. The second generation is repeated once if it is more than 1.5x slower than the first. Further repeats: not found.
- Fits ms/token to base, upload, CPU, split and overlap terms by least squares; falls back to a model without overlap if the fit is not physical. Replays the recorded routing trace through a Python copy of the cache logic, skipping the first half of tokens. For each cache size, picks the lowest CPU share within 5% of the fastest predicted speed. Stops with an error if fit error exceeds 10%.
- Assumes: `-m` present; experts in host memory (`-cmoe`, `-ncmoe` or `-ot`); the log reports free device memory; the machine is idle; Windows stops the server with CTRL_BREAK.
- Writes to `--out` (default `moe-cache-tune`): `command.txt`, and per run `run-{mib}-{share}.log`, `.trace`, `.json`. Reuses completed runs; clears the folder if the command changed. Options `--max-mib` and `--markdown`.

**Ollama.** The scheduler and estimator are in `llm/memory.go` and `server/sched.go`. A cached copy of v0.9.0 `llm/memory.go` exposes `EstimateGPULayers(gpus, f, projectors, opts, numParallel) MemoryEstimate`, and the scheduler calls `llm.LoadModel` to size a model before scheduling. Source: https://cdn.jsdelivr.net/gh/ollama/ollama@0.9.0/llm/memory.go and https://cdn.jsdelivr.net/gh/ollama/ollama@0.9.0/server/sched.go. The exact layer formula was not read (the GitHub raw path returned 404). Ollama's blog says its new engine measures memory exactly rather than estimating it: https://ollama.com/blog/new-model-scheduling

**LM Studio.** Official v0.3.14 notes describe a "Limit Model Offload to Dedicated GPU Memory" mode that reduces GPU offload so weights fit dedicated VRAM, with the rest in system RAM; it is CUDA-only. Source: https://lmstudio.ai/blog/lmstudio-v0.3.14 . Bug reports show a memory estimate split into weights and context, and a warning "failed to fit parameters to free device memory" from `common_fit_params` when layers were set manually: https://github.com/lmstudio-ai/lmstudio-bug-tracker/issues/2138 . No official doc on the estimate formula was found.

**Strata (Niko1221/Strata), docs/DETAILS.md.** Source: https://raw.githubusercontent.com/Niko1221/Strata/main/docs/DETAILS.md (fetch truncated at 100,000 of 213,466 characters).
- Setup: `--setup`, `--model`, `--family`, `--gguf-dir`, `--context`, `--low-ram on|off|resident|mmap`, `--gpus`, `--kv int8|q4_0|k8v4`, `--vram-reserve-mib`, `--resident-budget-gib`, `--ram-keep-gib`, and others.
- Calibration: `START-HERE.bat --calibrate` (Linux `./setup.sh --calibrate`) measures settings on the PC and keeps one only if more than 3% faster. This is the closest thing to a tune step found in the doc.
- Setup estimates memory and recommends context limits (e.g. up to 128K for IQ3 at 262K, unmeasured).
- Measured hardware: RTX 5070 12 GB, Ryzen 5 7600, 64 GB DDR5-5200 (setup defaults). Other cards listed; several cells unmeasured.
- `strata bench`, `tools/strata_bench.py`, `COMMUNITY_BENCHMARKS`: not found in the read portion. The rest of the 213k-character page was not read.

**KTransformers** (https://github.com/kvcache-ai/ktransformers, Apache-2.0). The page says the kernel supports "Heterogeneous expert placement (hot experts on GPU, cold experts on CPU)" and links to an expert-scheduling tutorial. Placement rule names, options, attention placement and per-machine tuning: not found in the page. The YAML files named are training configs.

**Other tuners.** Not searched beyond the above. Gap.

## 2. Benchmark tools and formats

**llama-bench** (https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/llama-bench/README.md)
- Key options and defaults: `-r`/`--repetitions` 5; `-p`/`--n-prompt` 512; `-n`/`--n-gen` 128; `-pg`; `-d`/`--n-depth` 0; `-b` 2048; `-ub` 512; `-ctk`/`-ctv` f16; `-ngl` -1; `-ncmoe`/`--n-cpu-moe` 0; `-sm` layer; `-fa` auto; `-lm`/`--load-mode` auto; `-ot`; `-ts`; `--no-warmup`; `-fitt`; `-fitc`; `--list-devices`.
- Output: `-o` md (default), csv, json, jsonl, sql; `-oe` for stderr.
- Measures pp and tg in t/s with standard deviation; CSV/JSON/SQL add `avg_ns` and `stddev_ns`; JSON adds per-run `samples_ns` and `samples_ts`. Tokenization and sampling are excluded per the README.
- Warm-up: skipped only with `--no-warmup`; default warm-up behaviour not described. Memory use at runtime: not found (only model file size).
- Records build commit, cpu_info, gpu_info, backends, model fields, all key settings, and `test_time`.

**Strata bench and community results.** Not found (see above). The Strata benchmark protocol file was not retrievable at its raw path (404).

**LocalScore** (https://github.com/cjpais/LocalScore, Apache 2.0). Reports prompt processing tok/s, generation tok/s and time to first token in ms, combined into a score (1000 excellent, 250 passable). Platforms: CPUs, NVIDIA, AMD, Apple Silicon; single GPU only. Runs, warm-up, memory and the exact uploaded fields: not found. Mozilla Builders page: https://builders.mozilla.org/announcing-localscore/

**MLPerf Client** (https://mlcommons.org/benchmarks/client). MLCommons consortium benchmark for PCs, with CLI and GUI. v1.0 adds Llama 2 7B Chat, Llama 3.1 8B Instruct and Phi 3.5 Mini Instruct. Backends include ONNX Runtime, OpenVINO and llama.cpp with Metal on Mac. Repeat and warm-up rules: not read.

**Community leaderboards.** LocalScore has a public database (see above). Others: not found in this research.

## 3. Measuring hardware from a program

- **NVIDIA:** `nvidia-smi --query-gpu` fields include `driver_version`, `memory.total`, `pcie.link.gen.current` (may drop when idle), used with `--format=csv`. Sources: https://www.dell.com/support/kbdoc/en-in/000190243/na and https://docs.nvidia.com/deploy/nvidia-smi/index.html.md (run `nvidia-smi --help-query-gpu` for the full list). `pcie.link.width.current`: not confirmed by any source in this research. NVML C functions `nvmlDeviceGetCurrPcieLinkGeneration` and `nvmlDeviceGetPcieLinkMaxSpeed` exist in the device-queries section: https://docs.nvidia.com/deploy/archive/R535/nvml-api/group__nvmlDeviceQueries.html . Their units and return details were not read; check the current NVML docs.
- **AMD ROCm SMI:** not searched.
- **Windows RAM:** `Win32_PhysicalMemory` has `ConfiguredClockSpeed` (MHz, 0 if unknown) and `Speed`. Microsoft: https://learn.microsoft.com/windows/win32/cimwin32prov/win32-physicalmemory . One Barracuda page gives a conflicting unit for `Speed`; prefer Microsoft's docs. Configured speed may be below rated speed depending on BIOS.
- **Linux topology:** the sysfs path `/sys/devices/system/cpu/cpuN/topology/thread_siblings_list` was recalled from memory and not verified by a source in this research. Check the kernel sysfs docs.
- **CPU features (AVX2, AVX-512):** not searched.
- **Memory bandwidth tests:** STREAM (John McCalpin, University of Virginia) https://www.cs.virginia.edu/stream/ref.html . The license permits free use and redistribution; results called "STREAM" must follow the Run Rules, and modified code must be labelled "tuned" (per a search summary; the LICENSE file at https://www.cs.virginia.edu/~mccalpin/stream/FTP/Code/LICENSE.txt was not fetched). Intel's memory-bandwidth-benchmarks repo is discontinued: https://github.com/intel/memory-bandwidth-benchmarks
- **GPU and PCIe copy tests:** nvbandwidth (https://raw.githubusercontent.com/NVIDIA/nvbandwidth/main/README.md) measures memcpy bandwidth between host and device and device to device via copy engine (`_ce`) or SM kernels (`_sm`). Output via `-F`/`--format` text (default), json or perf; list tests with `nvbandwidth -l`. The README says Windows builds are possible with MSVC 2019+ and the CUDA Toolkit on PATH; there is no Windows section. The README does not name a license; a Gitee mirror says Apache-2.0 (https://gitee.com/ming0041/nvbandwidth), which needs checking on the GitHub repo. CUDA samples `bandwidthTest`: licence and Windows support not found in this research.

## 4. Benchmark methodology

- Papers agree on discarding warm-up runs and reporting several trials, but not on counts. Examples: a consumer-GPU study used two untimed generation passes before each run, aiming to let clocks settle (https://arxiv.org/pdf/2605.00519 , check the exact text); an edge study required a temperature change under 2 C over 60 s, 10 minutes of equilibration, one discarded warm-up, then 20 iterations (https://arxiv.org/pdf/2604.24785 ); a reproducibility protocol used a 30 s warm-up excluded from timing (https://arxiv.org/pdf/2610.09778 ); another averaged three timed runs and another reported the median with P99 over 100 passes (https://arxiv.org/pdf/2603.23640 ).
- Thermal and power: the edge study above is the only source here that states a thermal stability gate. Power-limit and background-load guidance: not found in this research.
- llama-bench's default is 5 repetitions with mean and standard deviation (see section 2).
- An IETF working draft on LLM benchmarking methodology exists (https://datatracker.ietf.org/doc/html/draft-gaikwad-llm-benchmarking-methodology ). It is a work in progress and should be cited as such.
- Recommendation for paddock, from these sources: discard at least one warm-up generation; record the median and the range over at least 5 runs (llama-bench's default); gate on thermal stability or log temperature; log the power limit and background load with each result. These are suggestions drawn from the sources above, not a measured standard.

## Gaps

- CUDA `bandwidthTest` licence and Windows support.
- ROCm SMI, Linux sysfs details, CPU feature detection.
- Ollama's layer formula (raw GitHub path returned 404).
- Strata's full `tune` and bench sections (fetch truncated).
- Official llama.cpp server docs for `--fit` defaults.
- MLPerf Client and LocalScore run and warm-up rules.
- Power-limit and background-load guidance from a citable source.
