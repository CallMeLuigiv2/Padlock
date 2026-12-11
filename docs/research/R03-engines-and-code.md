> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R03-check.md`. Where the check disagrees with this text, the check wins.
>
> **Out of date on one key point.** Mainline llama.cpp has had a per-expert GPU cache since 2026-10-07: `--moe-cache-mib` and `--moe-cache-cpu-share` (PRs #29887, #30112 and #30966, all merged), with a tuning script, `scripts/moe-cache-tune.py`. The checker found this, and engineering confirmed it on GitHub on 2026-12-11.

# R03: Engines and code for CPU/GPU hybrid MoE inference

Scope: read-only research on llama.cpp (ggml-org master as of 2026-12-11), Strata (Niko1221), and other hybrid MoE engines. Nothing was cloned, installed or run. Sources are web pages and raw files fetched during this session. Line numbers and PR states come from the fetched pages and may have moved since. Where a page was truncated, that is stated.

## 1. llama.cpp

### 1a. Expert placement options

- `--n-cpu-moe N` (`-ncmoe`) keeps the expert weights of the first N layers in system RAM. `--cpu-moe` (`-cmoe`) moves all expert weights to CPU. `-ot` / `--override-tensor` takes a tensor-name pattern and a buffer type, so any matching tensor can be placed on a chosen device. `--cpu-moe` is shorthand for a pattern like `exps=CPU`. Sources: [HF guide by Doctor-Shotgun](https://huggingface.co/blog/Doctor-Shotgun/llamacpp-moe-offload-guide), [llama-server man page](https://manpages.debian.org/unstable/llama.cpp-tools/llama-server.1.en.html) (Debian packaging, not the upstream tree).
- The `--n-cpu-moe` counting direction (from the highest layer index down) is stated in a third-party guide ([llmhardware.io](https://llmhardware.io/guides/moe-hybrid-gpu-cpu-offloading-guide)). Not confirmed in source.
- Wiring of `--cpu-moe` / `--n-cpu-moe` is in `common/arg.cpp` (around lines 2284 and 2291 at the time of [issue #20757](https://github.com/ggml-org/llama.cpp/issues/20757)). The auto-fit placement of MoE tensors is in `src/llama.cpp` (around lines 481-509 at that time). Both line numbers are from an older snapshot.
- Auto-fit logic is in `common/fit.cpp` and `common/common.cpp`, per the comments on [PR #26563](https://github.com/ggml-org/llama.cpp/pull/26563).
- Op offload for large batches (copying CPU-resident expert weights to the GPU for prompt processing): described in the HF guide above. Source location not confirmed.
- A flag for a per-layer MoE expert cache, `--moe-cache-mib`, is mentioned only in third-party blog posts. Not found in the upstream source I could read. Treat as unverified.

### 1b. Finer than whole layers? Caching and overlap

- **Per-expert placement within a layer:** not found in mainline. Placement is per tensor or per layer.
- **Per-expert GPU caching:** merged? Not found as a merged mainline feature. The most relevant work is [PR #26563](https://github.com/ggml-org/llama.cpp/pull/26563), "Expert caching that greatly increases performance. Self contained, off by default, use -ehs N to activate". It has `-ehs N` / `--expert-hot-s N` (GPU hot-store slot count, default 0, `-1` autofits), `--ecf`, `--expert-heat-decay`, `--expert-heat-log-period`, `--expert-hyst` (default 1.3), `--expert-dwell`, and `LLAMA_EXPERT_HOT_FORCE=1`. Files named in its commits and comments: `llama-expert-heatmap`, `llama-expert-tier`, `ggml-cpu-mul-mat-id-cold.c`, `common/fit.cpp`, `common/common.cpp`, `llama-context.cpp`. Author reports 1.7-2.1x decode on Qwen3.6-35B-A3B with 8 GB VRAM, CUDA only, single-token decode only. Status per the page: the PR was closed 2026-08-09. A successor, PR #26824, was also closed. Open follow-up is #30059. The page does not make the live PR clear.
- **Proposed / prototype:** [Issue #20757](https://github.com/ggml-org/llama.cpp/issues/20757), "Two-tier GPU+RAM expert cache for MoE offload (pluggable eviction policy)". It proposes a persistent GPU slot buffer (`--moe-expert-cache-size N`), a pinned RAM tier, and a `ggml_moe_cache_policy` struct with LRU, SLRU, LFU and FIFO. The issue was closed as completed on 2026-04-08, but comments continue to 2026-10-26. The page cites a Vulkan PoC (27.9 to 35.1 tok/s), a static hot/cold split (+26% on Qwen3-Coder-Next), and [discussion #28248](https://github.com/ggml-org/llama.cpp/discussions/28248) (+84% decode at N=64). Not verified in source.
- **On-demand paging with a Metal sidecar:** [Discussion #23324](https://github.com/ggml-org/llama.cpp/discussions/23324). PoC only (Metal). Per-layer slot pool, `kernel_moe_interceptor`, CPU sidecar thread doing LRU, `MTLSharedEvent` sync. New flags `--moe-n-slots`, `--moe-n-layers`, `--no-mmap`, `--no-warmup`. Fork PR `kisasexypantera94/llama.cpp/pull/2`. Not merged.
- **Prefetch:** `ggml_backend_sched_prefetch_inputs` (see 1c) prefetches the next split's inputs. Expert-level prefetch was not found. Issue #20757 proposes `POSIX_MADV_WILLNEED` / `POSIX_MADV_DONTNEED` on the mmap path (`src/llama-mmap.cpp`, around line 436 at that time).
- **CPU/GPU overlap inside a layer:** not found in mainline as a design. Overlap happens between splits and through the scheduler's async copies (see 1c). The #26563 cold kernel computes cold experts on CPU while the GPU computes hot ones, per its description.

### 1c. ggml backend scheduler

Source: [`ggml/src/ggml-backend.cpp`](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/ggml/src/ggml-backend.cpp), fetched 2026-12-11. The file is long and the fetch was truncated at about 100k of 128k characters. Functions named there:

- `ggml_backend_sched_split_graph`: assigns each node a backend in several passes and starts a new split when the backend changes or a weight is in an incompatible buffer. Creates copy tensors when a source is on another backend.
- `ggml_backend_sched_compute_splits`: per split, copies inputs, then calls `ggml_backend_graph_compute_async` on the split's backend. Records an event after the split.
- `ggml_backend_sched_copy_input`: uses `cpy_tensor_async` if the backend provides it. Otherwise it synchronizes the source backend and does a blocking copy.
- `ggml_backend_sched_prefetch_inputs`: starts async reads of the next split's inputs and records an event.
- `ggml_backend_event_wait`: the next split waits on its backend's previous event.

**Does the GPU wait for the CPU?** Not always. The GPU split waits on events. It is blocked only on the fallback synchronous copy path, or when a split has no event to wait on, in which case the scheduler synchronizes the previous backend. The fetched text does not say which path an MoE layer takes with the current code. That needs a read of the full file and a profile. Unverified.

### 1d. CUDA graphs with CPU splits

- [PR #18593](https://github.com/ggml-org/llama.cpp/pull/18593): "CUDA: disable cuda graph when using n-cpu-moe". Shipped in release b7625.
- [PR #18934](https://github.com/ggml-org/llama.cpp/pull/18934): "ggml-cuda: enable cuda-graphs for n-cpu-moe" (split-wise CUDA graph). Shipped in release b7821.
- [PR #26802](https://www.turintech.ai/blog/inside-llama-cpp-pr-26802) (per a blog post): graphs were disabled for any MoE model with an unquantized expert node. The fix only disables them when the synchronizing fallback runs, claimed +13%. Merge status not confirmed. Read the PR directly.
- Current state on master: not confirmed. Check whether #18934 and #26802 are in your build.

## 2. Strata (Niko1221/Strata)

Sources: [repo](https://github.com/Niko1221/Strata), [DETAILS.md](https://raw.githubusercontent.com/Niko1221/Strata/master/docs/DETAILS.md), [HOW_IT_WORKS.md](https://raw.githubusercontent.com/Niko1221/Strata/master/docs/HOW_IT_WORKS.md), [LICENSE](https://raw.githubusercontent.com/Niko1221/Strata/master/LICENSE). Licence: MIT, "Copyright (c) 2026 Niko1221 and the Strata contributors".

**Repository layout (verified from the repo page):**
- Top-level directories: `app`, `docs`, `engine`, `terminal`, `tools`, `notices`, `.github`.
- `engine/` contains `bench`, `cmake`, `include/strata`, `metal`, `spark`, `src`, `sycl`, `tests`, `third_party`, plus `CMakeLists.txt` and `CMakePresets.json`.
- `engine/third_party/ggml`: the ggml copy, per HOW_IT_WORKS.md.
- `terminal/tools/make_profile.py`, `terminal/tools/replay_cache_policy.py`, `terminal/tools/draft_vocab.py`: named in DETAILS.md.
- `engine/src/core/verify.cpp`, `engine/metal/kernels/moe_mm.metal`: named in DETAILS.md (Metal NaN-guard work).

**Where each piece lives:**
- **Expert cache (most-used experts in VRAM, adapting while chatting):** described in HOW_IT_WORKS.md under "Who does what" (GPU holds mixers, routers, shared experts, output head, MTP layer, KV cache, plus an expert cache filling the rest of VRAM; about 700 experts per extra GB). DETAILS.md "Speed" and "The expert cache size is a budget" sections cover `--expert-cache N` and `--adapt-every`, `--adapt-swaps`, `--adapt-decay`. Hit rate is at `GET /metrics`. **Exact source file for the cache: not found** (the engine `src/` listing was not expanded).
- **CPU expert kernels:** HOW_IT_WORKS.md "Who does what" ("RAM holds all 24,576 experts, pinned; the CPU computes the uncached experts while the GPU works on the cached ones; AVX-512 or AVX2, with ggml's kernels for the i-quants"). DETAILS.md: `--pool-workers`, `STRATA_IQ_MT_MIN`, `--pcie-frac`. **Exact source file: not found.**
- **Layer-ahead streaming over PCIe:** HOW_IT_WORKS.md "Reading long texts" says the next layer's experts stream to the GPU while the current layer's attention runs. DETAILS.md "Memory modes": `--kv-streaming`, Linux file tier with `STRATA_IO_PREFETCH=1`, `STRATA_LOOKAHEAD_K`, `STRATA_IO_PREFETCH_DEPTH` (2), `STRATA_IO_PF_THREADS` (8), `STRATA_IO_PF_GATE`. **Exact source file: not found.**
- **Prompt-lookup drafter:** HOW_IT_WORKS.md "Guess, then check" (up to 5 tokens copied from earlier context; verified like MTP drafts). DETAILS.md "Draft layer": `--mtp`, `--spec N` (setup default 4), `--spec-min-p` (0.5), `--lookup-chain-min` (default 3), `--draft-vocab`, `STRATA_SPEC_PROB`. **Exact source file: not found.**

**What it reuses from ggml vs its own:** HOW_IT_WORKS.md says it is "built with parts of llama.cpp / ggml, under the MIT license, located at `engine/third_party/ggml`." Ideas credited to Splash, ninfer and HyperQwen. The split between reused ggml code and Strata-written code is not stated, and the engine source was not read. **Not found** at file level.

**CUDA graphs and ggml reuse:** the DETAILS.md fetch was truncated at about 100k of 213k characters. CUDA graph details are in the unread part. Not found in the portion read.

**Note:** the search snippet about Strata's "24,576 experts" and "expert profile" is consistent with HOW_IT_WORKS.md. The unrelated `github.com/ro99/strata` repo was not examined.

## 3. Other engines

| Engine | Key technique | Licence (checked) | Windows | Qwen MoE |
|---|---|---|---|---|
| llama.cpp (ggml-org) | `-ot`, `--n-cpu-moe`, `--cpu-moe`, split scheduler, PR #26563 expert cache | MIT (per repo) | Yes (base project) | Yes, Qwen MoE GGUFs via base loader |
| ik_llama.cpp (ikawrakow) | Fork of llama.cpp with its own MoE offload tuning; README warns of issues with `--cpu-moe`, `--n-cpu-moe` and tensor overrides, and with graph split mode | [MIT](https://raw.githubusercontent.com/ikawrakow/ik_llama.cpp/main/LICENSE) | Build docs for Windows linked from README (`docs/build.md`), not read; README mentions "Windows" only as a build option | Not confirmed for Qwen3.5/3.6 MoE in the fetched pages |
| KTransformers (kvcache-ai) | Hot experts on GPU, cold on CPU; AMX/AVX kernels; SOSP'25 paper | [Apache 2.0](https://raw.githubusercontent.com/kvcache-ai/ktransformers/main/LICENSE) | Native Windows mentioned once (Aug 2024 update in README); not confirmed for current builds | Yes: Qwen3MoE (Apr 2025), Qwen3-Next (Sep 2025), Qwen3-30B-A3B SFT example; Qwen3.5 only as a config filename. Source: [README](https://github.com/kvcache-ai/ktransformers) |
| PowerInfer (SJTU-IPADS) | Neuron-level hot/cold split (GPU hot neurons, CPU cold) | [MIT](https://raw.githubusercontent.com/SJTU-IPADS/PowerInfer/main/LICENSE) | Not confirmed | Not checked; original paper targets dense ReLU LLMs |
| Strata (Niko1221) | VRAM expert cache, CPU expert kernels, PCIe layer-ahead, prompt-lookup drafter | [MIT](https://raw.githubusercontent.com/Niko1221/Strata/master/LICENSE) | Yes (README: Windows builds for RTX 30/40/50) | Yes (per DETAILS.md Qwen-model table; Qwen3.6 model names cited) |

Other engines in 2026 were not surveyed beyond these five. No further engines were verified.

## 4. Own reading: what a fork would have to change

This section is my reading and inference, not verified by running code.

For per-expert GPU caching with CPU/GPU overlap in a llama.cpp fork, the subsystems that would need to change are:

1. **Placement and tensor allocation** (`src/llama.cpp` auto-fit, `common/fit.cpp`, `common/arg.cpp`): add a per-expert placement mode. Today the unit is a tensor or a layer. Expert-level slots need their own buffer type and a mapping from expert ID to slot.
2. **MoE op** (`ggml/src/ggml-cuda/` `MUL_MAT_ID` path and the CPU path `ggml-cpu-mul-mat-id-cold.c` from #26563): the op must accept a remap from global expert IDs to slot IDs and handle cold experts on the CPU. This is the largest change.
3. **Scheduler** (`ggml/src/ggml-backend.cpp`, `ggml_backend_sched_split_graph` and `ggml_backend_sched_compute_splits`): a cold-expert op splits the graph in a way that is not already modelled. Overlap needs CPU and GPU work in one split, or events between them. The current split model assumes whole-split handoff.
4. **Eviction and heat tracking** (`llama-expert-heatmap` and `llama-expert-tier` as in #26563, or the policy struct in #20757): counters per expert, a decay, hysteresis, and swap policy.
5. **CUDA graphs** (`ggml-cuda` graph capture, #18593 / #18934 / #26802): slot remapping changes the graph's buffer addresses between tokens. The fork must either keep addresses fixed (persistent slot buffer) or disable graphs for MoE layers.
6. **Loader and memory** (`src/llama-mmap.cpp`): on Windows there is no `POSIX_MADV_WILLNEED`. The page-in path needs a Windows equivalent, or the fork accepts a plain copy.

The main risks: the scheduler handoff (item 3) and graph capture (item 5), which is where #18593 and #26802 show the instability. The Windows path (item 6) is also a gap in the reviewed upstream work, which is Metal or CUDA only.

## Open items and gaps

- Not found: exact `ggml-backend.cpp` line numbers on current master. The fetch was truncated.
- Not found: Strata's engine source file paths for the cache, CPU kernels, PCIe streaming and drafter.
- Not found: the current merge status of PR #26563, #26824 and #30059 (the fetched page disagreed about the live PR).
- Not found: current Windows status of ik_llama.cpp and PowerInfer.
- Unverified: the `--moe-cache-mib` flag from blog posts.
