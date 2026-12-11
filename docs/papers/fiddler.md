# Fiddler: CPU-GPU Orchestration for Fast Inference of Mixture-of-Experts Models

> Note written by Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2402.07033), read through a summarizing fetch. The fetch returned a condensed account with section and figure numbers, not the raw text. Section and figure numbers below are as the summary gave them. Every number needs a check against the HTML before it is used.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `fiddler-check.md` disagrees with this note, the check wins.

## Citation
Keisuke Kamahori, Yile Gu, Kan Zhu, Baris Kasikci et al. ICLR 2025 (arXiv 2402.07033). Links: abstract https://arxiv.org/abs/2402.07033, full text https://arxiv.org/html/2402.07033. Code licence and language: not stated in the summary.

## The problem, in one paragraph
A MoE model whose weights do not fit in GPU memory has to move expert weights over PCIe, or run them on the CPU. Moving a whole expert per token is slow. Fiddler keeps the non-expert layers on the GPU, keeps a set of popular experts on the GPU, and for every expert that is not on the GPU chooses per call between copying the weights to the GPU and running the expert on the CPU. The choice uses measured latencies.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | Quadro RTX 6000 24 GB (Env 1); RTX 6000 Ada 48 GB (Env 2), Table 1 | RTX 4070, 12 GB |
| CPU, RAM | Xeon Gold 6126, 48 cores (Env 1); Xeon Platinum 8480+, 112 cores (Env 2), Table 1 | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral-8x7B in 16-bit, over 90 GB (Sec. 4.1); 256 experts per layer in Table 1 | Qwen4-35B-A3B, 256 experts, 8 active |
| Batch | 1 request at a time (Sec. 4.1) | 1 |
| OS, engine | not stated; baselines include llama.cpp b2956 (Sec. 4.1) | Windows, llama.cpp |

## How it works
1. Initialization (Sec. 3.1, 3.3): non-expert layers always on GPU. The remaining GPU memory is filled with the most popular experts, chosen by offline profiling on ShareGPT calibration data (Sec. 3.4). Other experts stay in CPU memory.
2. Three execution scenarios for an expert (Sec. 3.2, Figure 3): (a) weights already on GPU, run on GPU; (b) copy weights to GPU, then run on GPU; (c) copy the activations to CPU, run on CPU, copy the output back.
3. Split decision per expert with input size s (Sec. 3.3, Algorithm 1): on GPU if resident; otherwise on GPU with transfer if cpu_lat(s) > gpu_lat(s) + trans_lat(); otherwise on CPU. GPU latency is treated as constant in s. CPU latency is linear in s. Constants are measured at startup.
4. A custom AVX512_BF16 expert kernel on the CPU (Sec. 3.4), because native PyTorch lacks that path.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Single-batch tokens/s, average | 1.26x | llama.cpp (best baseline) | Env 1 and Env 2 | Abstract, Sec. 4.2, Figure 4 |
| Long-prefill TTFT, average | 1.07x vs DeepSpeed-MII, 1.65x vs Mixtral-Offloading | as listed | Env 1/2 | Sec. 4.2, Figure 5 |
| Beam search tokens/s, average | 11.57x | llama.cpp | Env 1/2 | Sec. 4.2, Figure 6 |
| Weight transfer vs GPU compute | 2 to 5x longer | n/a | Env 1 | Appendix A, Figure 7 |
| Expert-popularity hit rate, Env 1 | best 25.2%, worst 18.7%, random 21.9% | n/a | Env 1 | Appendix C, Figure 8 |
| Expert-popularity hit rate, Env 2 | best 53.0%, worst 44.6%, random 48.8% | n/a | Env 2 | Appendix C, Figure 8 |

## Lossless?
The paper runs the uncompressed 16-bit model and moves only where the work runs. The summary says the design implies identical outputs and that the paper runs no explicit output-equivalence test (Sec. 2.2 quote: "without modifying the model structure or accuracy"). For us this is not automatically token-identical: an expert run on the CPU uses a different kernel and a different order of floating-point sums than the GPU kernel. A token can flip if the logits are close. The check must be our own token-identical test on our kernels.

## What transfers to us, and what does not
- **Per-expert CPU-or-copy decision.** Holds in principle. At batch 1 the choice is simple: our routed experts are 12 MiB per layer per token. Read from RAM at a spec 57.6 GB/s, that is about 0.22 ms. Copy over PCIe 4.0 x16 at a spec 32 GB/s, that is about 0.39 ms. So on paper the CPU path is the faster one for a single miss, and the decision is memory-bound. The paper's latency model (GPU constant in s) matches batch 1 well. Measurement must confirm it on our PC.
- **Popular experts on GPU.** Holds, but the gain is small in their data: 3 to 5 points of hit rate over random (Appendix C). llama.cpp's LRU cache already keeps recent experts. Whether a static popularity set beats LRU for us is unknown until E16 measures our routing.
- **Their rule ignores that experts are called together.** Our case has 8 active experts per layer. A per-expert rule does not model the fused CPU call. HeteroMoE (paper 5) shows this matters.
- **Hardware.** Their baseline is a PCIe 3.0 or 4.0 server with 48 to 112 cores. Our 12-core CPU is much weaker on the CPU side. Their CPU-path gains are not ours.
- **Mixtral has 8 experts per layer and top-2.** Our 256 experts with top-8 means fewer hits per expert, so static placement is weaker for us than for them.

## Idea candidates
1. **Per-layer CPU-or-copy rule with our measured constants (L6, L3).** Mechanism: for each missed expert, run it on CPU if the measured CPU time is less than copy time plus GPU time. Build: a small timing probe at startup plus a branch in llama.cpp's `moe-cache-cpu-share` path. Expected effect: on spec numbers one miss costs about 0.22 ms on CPU versus 0.39 ms by copy, so each miss moved from copy to CPU saves about 0.17 ms per layer at spec speeds. Over 40 layers with 8 misses each, that bound is unknown until measured, because real RAM and PCIe speeds are below spec and E15a is not done. Do not claim a number yet.
2. **Popularity-based static placement at load time (L3).** Mechanism: choose the GPU expert set from a profile of our routing (E16). Build: a profile file and a load-time option. Expected effect: the paper's 3 to 5 hit-rate points (Appendix C) on our miss traffic. Per token, misses are 40 layers x 12 MiB x (1 - hit) at most 503 MB x (1 - hit). A 0.03 to 0.05 gain removes 15 to 25 MB per token, about 0.5 to 0.8 ms at 32 GB/s spec. This is an upper bound on the gain from the copy path only, and it is unknown whether the paper's gain carries over to 256 experts.

## Open questions
- Exact section numbering: the summary's Figure 4 reference in Sec. 4.2 is labelled Figure 6 in the captions for beam search. Check the HTML.
- Is their code public, and under what licence? Not stated in the summary.
- How does the latency model hold when a layer has 8 experts at once?
