# R03 fact-check

Checked 2026-12-11 with the GitHub API (read only), raw files from llama.cpp master, the Strata repo (tree and docs), and the cited web pages. About 52 claims checked: 33 confirmed, 5 wrong, 8 not in source or unverifiable, 6 uncited, 0 does-not-exist, 0 unreachable. The most important correction: the report says no per-expert GPU caching is merged in mainline llama.cpp, and that `--moe-cache-mib` is unverified. Both are wrong. Master `common/arg.cpp` defines `--moe-cache-mib` and `--moe-cache-cpu-share`, added by merged PRs #29887 (2026-10-07), #30112 (multi-GPU, 2026-10-08) and #30966 (run missed experts on CPU, 2026-11-07). Other wrong items: the `--n-cpu-moe` counting direction, the env var `LLAMA_EXPERT_HOT_FORCE`, and the "merge status not confirmed" for #26802 (merged). The report's section 1b and section 4 are therefore out of date. Statuses: C confirmed, W wrong, N not in source, U uncited or unverifiable.

| Claim | Status | Note / correction | Source |
|---|---|---|---|
| `--n-cpu-moe N` (`-ncmoe`), `--cpu-moe` (`-cmoe`), `-ot/--override-tensor` exist | C | master arg.cpp lines ~2741-2760. | raw.githubusercontent.com/ggml-org/llama.cpp/master/common/arg.cpp |
| `--n-cpu-moe` keeps experts of the first N layers on CPU | C | Help text says "first N layers". | same |
| `--n-cpu-moe` counts from the highest layer index down (third-party guide) | W | The cited llmhardware.io guide says the opposite: "N always counts from the first layer" (layers 0..N-1). Master help agrees. | llmhardware.io/guides/moe-hybrid-gpu-cpu-offloading-guide |
| `--cpu-moe` is shorthand for pattern like `exps=CPU` | C | Implemented as an override of the expert-tensor regex to CPU. | arg.cpp |
| HF guide and Debian man page exist | C | Both reachable (200). Contents not individually re-verified. | huggingface.co/blog/Doctor-Shotgun/llamacpp-moe-offload-guide |
| arg.cpp lines 2284/2291 and src/llama.cpp 481-509 (old snapshot) | N | Issue #20757 cites arg.cpp:2284,2291 and llama-mmap.cpp:436; the report's own caveat that these are old holds, master is now ~2741-2760. src/llama.cpp 481-509 not checked. | github.com/ggml-org/llama.cpp/issues/20757 |
| Auto-fit lives in `common/fit.cpp`, `common/common.cpp` | C | Files exist on master; #26563 touches both. | master tree |
| `--moe-cache-mib` appears only in blogs, not upstream source | W | In master arg.cpp (~line 2764): "GPU cache size in MiB for the MoE experts kept in the CPU". Also `--moe-cache-cpu-share` (CPU share of misses). Env `LLAMA_ARG_MOE_CACHE_MIB`. | arg.cpp |
| Per-expert GPU caching not a merged mainline feature | W | PR #29887 "llama : add a GPU cache for MoE experts kept in host memory" is merged (src/llama-moe-cache.cpp). Author reports 1.57-2.20x on RTX 4090/5090 (hit rates 72-89%), small batches only (<=32 tokens). #30112 adds multi-GPU; #30966 runs missed experts on CPU. Many more open PRs (#33283, #34318, ...). | github.com/ggml-org/llama.cpp/pull/29887 |
| PR #26563 title and `-ehs N` / `--expert-hot-s`, default 0, -1 autofit | C | Matches PR body and arg.cpp patch. | github.com/ggml-org/llama.cpp/pull/26563 |
| #26563 flags `--ecf`, `--expert-heat-decay`, `--expert-heat-log-period`, `--expert-hyst` (1.3), `--expert-dwell` | C | | same |
| `LLAMA_EXPERT_HOT_FORCE=1` | W | Not in the PR. The env vars are `LLAMA_ARG_EXPERT_HOT_S`, `LLAMA_EXPERT_CACHE_FORCE`, `LLAMA_EXPERT_HITRATE`, `LLAMA_EXPERT_DEBUG`. | #26563 diff |
| #26563 files: llama-expert-heatmap, llama-expert-tier, ggml-cpu-mul-mat-id-cold.c, fit.cpp, common.cpp, llama-context.cpp | C | Also llama-expert-hotstore.cpp. | PR files list |
| #26563: 1.7-2.1x decode, Qwen3.6-35B-A3B, 8 GB VRAM, CUDA only, single-token decode only | C | 1.72x and 2.07x; the PR table also shows a 0.84x regression on Qwen3.5-122B before tuning. | PR body |
| #26563 closed 2026-08-09, not merged | C | Closed, merged null. | gh api |
| #26824 closed | C | Closed 2026-08-10, not merged. | github.com/ggml-org/llama.cpp/pull/26824 |
| #30059 open follow-up | C | Open PR by the same author. "The page does not make the live PR clear" is resolved: #30059 is the open one. | github.com/ggml-org/llama.cpp/pull/30059 |
| Issue #20757 title, closed completed 2026-04-08, proposes `--moe-expert-cache-size`, policy struct LRU/SLRU/LFU/FIFO, `POSIX_MADV_WILLNEED` | C | It is an issue, not a PR. Vulkan PoC 27.9 to 35.1 tok/s and +26% on Qwen3-Coder-Next are in its comments. | github.com/ggml-org/llama.cpp/issues/20757 |
| Discussion #28248 (+84% decode at N=64) | C | RFC `--moe-expert-cache`. | github.com/ggml-org/llama.cpp/discussions/28248 |
| Discussion #23324: Metal PoC, `kernel_moe_interceptor`, LRU sidecar, MTLSharedEvent, `--moe-n-slots`, `--moe-n-layers`, `--no-mmap`, `--no-warmup` | C | Fork PR kisasexypantera94/llama.cpp/pull/2 is linked. | github.com/ggml-org/llama.cpp/discussions/23324 |
| Per-expert placement within a layer not in mainline | W | Superseded by the merged MoE cache (slots hold individual experts per layer). | PR #29887 |
| Expert-level prefetch not found | U | Not rechecked; open PR #31850 uploads expert copies on a separate stream. | PR #31850 |
| ggml-backend.cpp functions: split_graph, compute_splits, copy_input, prefetch_inputs, event_wait | C | All exist on master (lines 1535, 2353, 2229, 2295, 976). | ggml/src/ggml-backend.cpp |
| Does GPU wait for CPU: unverified | U | Writer flagged it as unknown; I did not profile it. | n/a |
| PR #18593 "CUDA: disable cuda graph when using n-cpu-moe", release b7625 | C | Merged 2026-01-04, release b7625 targets that commit. | github.com/ggml-org/llama.cpp/pull/18593 |
| PR #18934 "ggml-cuda: enable cuda-graphs for n-cpu-moe", b7821 | C | Merged 2026-01-24; tag b7821 published 2026-01-24. | github.com/ggml-org/llama.cpp/pull/18934 |
| PR #26802: graphs disabled for unquantized expert node; +13%; merge status unknown | W (partly) | Merged 2026-08-11. Title: "CUDA: only disable CUDA graphs when mul_mat_id actually needs a stream sync". +13% is the npl=16 parallel decode row, 1.08-1.13x elsewhere. The report's link is a blog, not the PR. | github.com/ggml-org/llama.cpp/pull/26802 |
| Strata repo, MIT, "Copyright (c) 2026 Niko1221 and the Strata contributors" | C | Default branch is `main` (the `/master/` URLs resolve too). | github.com/Niko1221/Strata |
| Top-level dirs app, docs, engine, terminal, tools, notices, .github | C | | repo tree |
| engine/ has bench, cmake, include/strata, metal, spark, src, sycl, tests, third_party, CMakeLists.txt, CMakePresets.json | C | | repo tree |
| engine/third_party/ggml | C | | repo tree |
| terminal/tools/{make_profile,replay_cache_policy,draft_vocab}.py | C | All exist. | repo tree |
| engine/src/core/verify.cpp; engine/metal/kernels/moe_mm.metal | C | Both exist. | repo tree |
| Expert cache: 24,576 experts, ~700 experts/GB, `--expert-cache`, `--adapt-*`, `/metrics` | C | HOW_IT_WORKS and DETAILS.md. | docs/HOW_IT_WORKS.md, docs/DETAILS.md |
| "Exact source file not found" for cache, CPU kernels, PCIe streaming, drafter | U | They exist: engine/src/core/expert_cache.cpp, expert_source.cpp, mtp.cpp, engine/src/q4lite/q4_moe_cpu*.cpp (CPU experts, AVX2 variant), engine/src/kernels/cuda/kv_stream.cu, engine/src/mgpu/pcie_link.cpp. I did not confirm which file implements which feature. | repo tree |
| Env/flags `STRATA_IO_PREFETCH`, `STRATA_LOOKAHEAD_K`, `STRATA_IO_PREFETCH_DEPTH` (2), `--kv-streaming`, `--pool-workers`, `--pcie-frac`, `STRATA_IQ_MT_MIN` | C | All in DETAILS.md. `STRATA_IO_PF_THREADS` (8) and `STRATA_IO_PF_GATE` appear once each. | docs/DETAILS.md |
| `--mtp`, `--spec N` (default 4), `--spec-min-p` (0.5), `--lookup-chain-min` (3), `--draft-vocab`, `STRATA_SPEC_PROB`, prompt-lookup up to 5 tokens | C | Also `--lookup-max-t` up to 16 on CUDA, later in DETAILS. | docs/DETAILS.md |
| Built with parts of ggml (MIT), credits Splash, ninfer, HyperQwen | C | | docs/HOW_IT_WORKS.md |
| CUDA graph details "not found" | U | DETAILS.md has them (e.g. CUDA graph launch of a verify window, lookup windows as CUDA graphs); I did not read them in full. | docs/DETAILS.md |
| Strata Windows builds for RTX 30/40/50 | C | README lists RTX 20/30/40/50 and a Windows installer. | README.md |
| Strata Qwen models (Qwen3.6) | C | Qwen3.6-35B-A3B and Qwen3.8-Flash-Next are in DETAILS. | docs/DETAILS.md |
| ik_llama.cpp MIT; README warns about `--cpu-moe`/`--n-cpu-moe` with graph split mode; Windows build doc | C | docs/build.md linked. | github.com/ikawrakow/ik_llama.cpp |
| KTransformers Apache 2.0; Windows native Aug 2024; Qwen3MoE Apr 2025; Qwen3-Next Sep 2025; Qwen3.5 only a config filename | C | | github.com/kvcache-ai/ktransformers |
| PowerInfer SJTU-IPADS, MIT | C | The repo has moved to Tiiny-AI/PowerInfer (MIT). | github.com/Tiiny-AI/PowerInfer |
| PowerInfer targets dense ReLU LLMs | U | Not checked. | n/a |

## Section 4 (own reading)

- Item 2 and the premise that a llama.cpp fork must add per-expert GPU slots with CPU-side cold experts: mainline already has this in `src/llama-moe-cache.cpp` (merged #29887, #30966), including an expert-to-slot cache and CPU compute of misses. Section 4 should be redone against that code.
- Item 5 (CUDA graphs): #18934 and #26802 are merged, so the graph question is about whether the moe-cache path keeps graphs on. I did not check that.
- Item 6 (Windows `POSIX_MADV_WILLNEED`): the madvise call exists in llama-mmap.cpp per #20757, which I did not recheck on master; the claim that the reviewed upstream work is "Metal or CUDA only" is contradicted in part by #29887, which is backend-generic as far as I read.
- Item 3 (scheduler): not tested.
