> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R02-check.md`. Where the check disagrees with this text, the check wins.
>
> **Out of date on one key point.** Mainline llama.cpp has had a per-expert GPU cache since 2026-10-07: `--moe-cache-mib` and `--moe-cache-cpu-share` (PRs #29887, #30112 and #30966, all merged), with a tuning script, `scripts/moe-cache-tune.py`. The checker found this, and engineering confirmed it on GitHub on 2026-12-11.

# R02: MoE offloading and CPU-GPU hybrid inference, literature map

Scope: published work on MoE expert offloading and CPU-GPU hybrid execution on limited hardware, expert usage skew, and speculative decoding with MoE offloading. Sources are arXiv abstracts, arXiv HTML pages, conference pages and search snippets. Where I did not open the full paper, I say so. Speedups are the authors' numbers against the baselines they chose, not independent measurements.

Method note: about 20 searches and 3 page fetches. Items marked "abstract only" were not read in full.

## 1. Papers

**Fiddler: CPU-GPU Orchestration for Fast Inference of Mixture-of-Experts Models** (Kamahori, Tang, Gu, Zhu, Kasikci; UW and Tsinghua; ICLR 2025)
- URL: https://arxiv.org/abs/2402.07033 (ICLR: https://proceedings.iclr.cc/paper_files/paper/2025/hash/8cd1ce03ea58b3d7dfd809e4d42f08ea-Abstract-Conference.html)
- Idea: experts that are not on the GPU run on the CPU. Only activations cross the bus, not expert weights. The plan per expert depends on input size: small batches go to the CPU, large ones copy weights to the GPU.
- Hardware/models: Mixtral-8x7B on a 24 GB GPU (ICLR 2024 page: over 3 tokens/s uncompressed). Other GPUs (Quadro RTX 6000, L4) in earlier versions.
- Speedup: arXiv v3 reports 1.26x single-batch, 1.30x long prefill, 11.57x beam search. Earlier text cites about 8.2x and 10.1x single-batch latency over offloading baselines. The numbers differ by version; check the version you cite. https://arxiv.org/html/2402.07033v3
- Lossless: yes, same weights and math.
- Code: github.com/efeslab/fiddler (link from the ICLR abstract page; not opened).

**MoE-Infinity: Activation-Aware Expert Offloading ... / Efficient MoE Inference on Personal Machines with Sparsity-Aware Expert Cache** (Xue, Fu, Lu, Mai, Marina; Edinburgh)
- URL: https://arxiv.org/abs/2401.14361 (v3: https://arxiv.org/html/2401.14361v3)
- Idea: trace expert activation per request, not as long-run statistics, and use that trace for caching and prefetching. Targets batch size 1 on personal machines.
- Hardware/models: not checked in the snippets I read.
- Speedup: the later version reports 3.1-16.7x per-token latency versus vLLM, Ollama, DeepSpeed and BrainStorm (abstract only).
- Lossless: yes (caching and prefetch).
- Code: github.com/TorchMoE/MoE-Infinity (from search result; not opened).

**HOBBIT: A Mixed Precision Expert Offloading System for Fast MoE Inference** (Tang, Liu, et al.)
- URL: https://arxiv.org/abs/2411.01433
- Idea: token-level dynamic expert loading, layer-level adaptive prefetching, sequence-level multidimensional caching. Cold experts are loaded at lower precision.
- Hardware/models: Mixtral and Phi-MoE on Jetson Orin and RTX 4090 (per a third-party paper, MatMoE, as quoted in the search snippet).
- Speedup: "up to 9.93x" decode speedup per the authors' abstract. A third-party reading gives 3-4x on desktop GPUs. Baseline: state-of-the-art offloading systems.
- Lossless: no. Lower precision for some experts changes outputs.
- Code: none. MatMoE (https://arxiv.org/pdf/2611.01704) says HOBBIT has no released code and reimplements it as a simulator.

**ProMoE: Fast MoE-based LLM Serving using Proactive Caching** (Song, Zhong, Chen, Chen; SJTU/IPADS)
- URL: https://arxiv.org/abs/2410.22134 (v3 revised Sept 2025)
- Idea: predict upcoming experts with a learned predictor and prefetch them into the GPU cache, so loads overlap compute. Uses a metric (GoodPred) to judge predictors and chunked prefetching.
- Hardware/models: not checked in detail.
- Speedup (v3 abstract): 1.78x average (up to 2.48x) prefill and 1.34x (up to 1.79x) decode versus hand-crafted caching baselines. v1 numbers differ (about 2.13x prefill, 2.84x decode), so check the version.
- Lossless: yes.
- Code: github.com/promoe-opensource/promoe; reportedly integrated in transformers and llama.cpp (from search summary; not opened).

**AdapMoE: Adaptive Sensitivity-based Expert Gating and Management for Efficient MoE Inference** (Zhong and five co-authors; PKU)
- URL: https://arxiv.org/abs/2408.10284
- Idea: sensitivity-based gating lets each token use a variable number of experts. Prefetching uses later layers' gating decisions as a signal for earlier layers. Per-layer cache sizes chosen by dynamic programming.
- Hardware/models: not checked.
- Speedup: about 1.35x over existing expert-management methods (per search summary).
- Lossless: no. Variable expert count changes computation (about 25% fewer activations versus top-2 at similar accuracy, per summary).
- Code: GitHub under PKU-SEC-Lab (link not opened).

**MoE-Lightning: High-Throughput MoE Inference on Memory-constrained GPUs** (Cao et al.; Berkeley and collaborators; ASPLOS 2025)
- URL: https://arxiv.org/abs/2411.11217
- Idea: a CPU-GPU-I/O pipeline schedule (CGOPipe, paged weights) plus a performance model (Hierarchical Roofline Model) to pick the execution policy. Batch (offline) throughput, not batch 1.
- Hardware/models: Mixtral 8x7B on one 16 GB T4; Mixtral 8x22B and DBRX on 2-4 T4s.
- Speedup: up to 10.3x throughput over offloading systems (Mixtral 8x7B, T4).
- Lossless: yes.
- Code: not checked.
- Follow-up: MoE-Lens (https://arxiv.org/abs/2504.09345) says MoE-Lightning's model ignores CPU memory limits and request characteristics.

**Pre-gated MoE: An Algorithm-System Co-Design for Fast and Scalable MoE Inference** (Hwang et al.; KAIST, USTC, Microsoft Research; ISCA 2024)
- URL: https://arxiv.org/abs/2308.12066
- Idea: the gate in block N selects the experts for block N+1, which removes the serial dependency so expert transfers overlap compute. This changes the model (it needs training changes), so it is not a drop-in for existing weights.
- Hardware/models: not checked.
- Result: 23% overhead versus a GPU-only baseline that fits the whole model; 4.2x lower peak GPU memory (per the paper's abstract as quoted in the snippet).
- Lossless: no. It needs a retrained or modified gate, so it does not apply to an existing checkpoint.
- Code: not checked.

**EdgeMoE: Fast On-Device Inference of MoE-based LLMs / Empowering Sparse LLMs on Mobile Devices** (authors not verified; the search snippet did not list them)
- URL: https://arxiv.org/abs/2308.14352
- Idea: expert-wise bitwidth adaptation plus predictive preloading of activated experts into the compute-I/O pipeline.
- Lossless: no (quantization).
- Code: linked from the arXiv page (not opened). Abstract only.

**SwapMoE: Serving Off-the-shelf MoE-based LLMs with Tunable Memory Budget** (Kong et al.; ACL 2024)
- URL: https://arxiv.org/abs/2308.15030; ACL: https://aclanthology.org/2024.acl-long.363
- Idea: keep a small set of "virtual experts" in memory and swap their weights by data locality and hardware profile. Trades accuracy for memory.
- Hardware/models: Switch Transformer on summarization (memory 14.2 GiB to 4.7 GiB, 50% latency reduction, Rouge-2 drop 0.041, per search summary).
- Lossless: no.
- Code: not checked.

**ExpertFlow** has two different papers with the same name.
- arXiv 2510.26730, "ExpertFlow: Adaptive Expert Scheduling and Memory Coordination for Efficient MoE Inference" (cs.DC/cs.AI/cs.PF). Reported stall time under 0.1% of baseline. URL: https://arxiv.org/abs/2510.26730 (abstract only; the author list in search results was inconsistent).
- arXiv 2410.17954 (Xin He et al.), predictive expert caching and token scheduling; reports up to 93.72% GPU memory reduction and up to 10x throughput over offloading baselines. URL: https://arxiv.org/abs/2410.17954 (abstract only).

**KTransformers: Unleashing the Full Potential of CPU/GPU Hybrid Inference for MoE Models** (Chen et al.; Tsinghua MadSys with Approaching.AI; SOSP 2025, DOI 10.1145/3731569.3764843)
- URL: https://madsys.cs.tsinghua.edu.cn/publication/ktransformers-unleashing-the-full-potential-of-cpu/gpu-hybrid-inference-for-moe-models/ (PDF linked there)
- Idea: GPU runs attention and dense layers, CPU runs sparse experts with optimized kernels (AMX). Coverage reports an "Expert Deferral" technique that lets the GPU continue without waiting for CPU experts. I have not verified Expert Deferral in the paper text.
- Hardware/models: DeepSeek-V3/R1 class (671B) per the project page. Benchmark numbers not read.
- Speedup: SGLang blog reports up to 4x decode speedup (https://www.lmsys.org/blog/2025-10-22-KTransformers). Baseline not checked.
- Lossless: not checked.
- Code: github.com/kvcache-ai/ktransformers (name from the search result).

**PowerInfer-2: Fast LLM Inference on a Smartphone** (Xue et al.; SJTU)
- URL: https://arxiv.org/abs/2406.06282
- Idea: neuron-cluster granularity cache over flash, heterogeneous CPU/GPU/NPU, I/O overlapped with compute.
- Hardware/models: smartphone; TurboSparse-Mixtral-47B at 11.68 tokens/s (per abstract snippet).
- Lossless: not checked. The MoE angle is neuron-level sparsity, not expert-level.

**Other 2025-2026 work found (abstract level only)**
- SP-MoE, speculative decoding and prefetching: https://arxiv.org/abs/2510.10302
- MoE-SpeQ, speculative quantized decoding with prefetch: https://arxiv.org/abs/2511.14102 (reports up to 2.34x over an offloading framework on Phi-MoE, memory-constrained device)
- SpecMoEOff, "Accelerating MoE Inference by Hiding Offloading Latency with Speculative Decoding" (Wang et al., Aug 2025): https://arxiv.org/abs/2508.21706 (up to 2.5x decode over state-of-the-art offloading; hardware and baselines not stated on the page)
- HeteroMoE, "Activation-Aware Balancing of Fused CPU and GPU Expert Execution for Offline MoE Inference" (Xu et al., arXiv 2611.40668): H100 and A6000 servers, DeepSeek-R1 and Kimi-K2, 1.16-4.40x end-to-end throughput versus the strongest baseline. Lossless not stated. No code link on the page. Offline, not batch 1.
- Efficient CPU-GPU Collaborative Inference for MoE on Memory-Limited Systems: https://arxiv.org/abs/2512.16473 (cache misses computed on CPU; abstract only)
- DALI, workload-aware offloading for local PCs: https://arxiv.org/abs/2602.03495 (abstract only)
- MoBiLE, mixture-of-big-little-experts on consumer GPUs: https://arxiv.org/abs/2510.12357 (up to 1.72x; changes outputs slightly)
- MoE-Spec, expert budgeting for speculative decoding (McDanel et al., Feb 2026): https://arxiv.org/abs/2602.16052 (10-30% over EAGLE-3 at "comparable quality"; not lossless; models and hardware not stated on the page)

Not found: a paper on llama.cpp's own expert placement (`--override-tensor` / CPU-MoE style hot-expert pinning) with measurements. I did not find a rigorous study of that flag's behaviour.

## 2. Expert usage skew

- Ban&Pick (arXiv 2509.06346) profiled Qwen3-30B-A3B on math, code and general tasks. Per-layer expert usage often reaches up to 6x the average, and the high-frequency experts vary by task in most layers. One expert was almost exclusively active on code. A few experts (e.g. L4E48) stay highly active on all tasks. https://arxiv.org/pdf/2509.06346
- HeteroMoE (arXiv 2611.40668), per a search snippet: the top 30% of experts receive 52-57% of activations across math, chat, code and long-context datasets. This is the only chat-vs-code skew number I saw, and it is from a systems paper, not a routing study. The fetched abstract did not contain this figure, so treat it as unconfirmed until the full text is read.
- DBES benchmark (arXiv 2605.18498): for Qwen3-30B-A3B-Instruct, intensive expert recruitment is concentrated in knowledge and math domains with pronounced sparsity elsewhere. For Qwen3-235B, code tasks show a trajectory shift between sub-tasks. Numbers not read.
- MoE-Sieve (arXiv 2603.24044) reports on OLMoE, not Qwen: code has the lowest routed-expert entropy, and Qwen's shared experts absorb task-agnostic capacity.
- "What Gets Activated" (arXiv 2601.10159): a small set of generalist experts is active across tasks.

Summary: skew is real and task-dependent (code concentrates on a few experts), but I did not find a published top-k coverage table for a 128-256 expert, 8-active Qwen model on chat versus code. That number has to be measured on our model.

## 3. Speculative decoding with MoE offloading

- Verifying k draft tokens loads the union of their experts. This is the cost named in MoE-Spec, DraftExpert (https://arxiv.org/abs/2607.24434) and SpecMoEOff. MoE-Spec shows that unique experts per layer approach the total expert count as the draft tree grows.
- Counterpoint: "Why Speculative Decoding Works Better Than Predicted on Sparse MoE Models" (https://arxiv.org/abs/2610.38981) reports that verifying 4 tokens on Qwen3-30B loads about 2.4 x k unique experts per layer (k = experts per token), versus 3.6 x k under uniform random routing (search snippet; full text not read). Routing overlap across draft tokens reduces the cost.
- SP-MoE and MoE-SpeQ prefetch experts during drafting, using the draft's time to hide loads.
- NVIDIA DGX Spark write-up (https://developer.nvidia.com/blog/3-ways-to-boost-moe-inference-on-nvidia-dgx-spark/): a 4-token verification can activate up to 32 experts versus 8 for one token. It also notes synthetic workloads overestimate speculative gains. Blog, not peer-reviewed.
- MTP and offloading: I found no paper that combines a built-in MTP head with expert offloading on a consumer GPU. Nemotron 3 Super (https://arxiv.org/pdf/2604.12374) uses MTP heads as an internal draft; the snippet I read did not show an offloading study, but I did not read the full paper.

## 4. Gaps (my own reading, not established fact)

1. Batch size 1 with a fine-grained MoE (128-256 experts, 8 active) on one 12 GB GPU is the regime most papers skip. Most offloading systems report batch throughput (MoE-Lightning, HeteroMoE) or serve on multi-GPU or phone hardware.
2. Built-in MTP draft heads have not been studied against offloading. The unique-expert cost of verifying an MTP draft (small k, shared trunk) is the case I would most expect to differ from the separate-draft-model papers. Unmeasured as far as I found.
3. The lossless question is often blurred. Several strong results (HOBBIT, AdapMoE, MoE-Spec, MoBiLE, EdgeMoE, Pre-gated) change weights, gates or outputs. Lossless-only comparisons on the same checkpoint are rare. Our constraint (same weights, same math) rules out most of the reported gains and leaves caching, placement, prefetch and CPU-GPU overlap.
4. Llama.cpp's hot-expert placement (which experts stay in VRAM with the `CPU-MoE` split) has no measured study I could find. A static "pin the top-N experts by measured frequency" policy versus per-layer split is an open comparison.
5. Expert skew on Qwen code-vs-chat with per-expert frequency tables is not published in a form I found; we would need our own trace.
6. Reproducibility: HOBBIT has no code, and several abstracts do not state the baseline or hardware. A fair comparison needs one harness on one machine, which is the setting of this project.

## Sources fetched directly (abstract pages)
- https://arxiv.org/abs/2611.40668 (HeteroMoE)
- https://arxiv.org/abs/2602.16052 (MoE-Spec)
- https://arxiv.org/abs/2508.21706 (SpecMoEOff)

Everything else comes from search-result snippets or summaries and has not been opened.
