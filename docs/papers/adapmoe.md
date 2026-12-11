# AdapMoE: Adaptive Sensitivity-based Expert Gating and Management for Efficient MoE Inference

> Note written by Claude Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2408.10284, v1).
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `adapmoe-check.md` disagrees with this note, the check wins.

## Citation
Shuzhang Zhong, Ling Liang, Yuan Wang, Runsheng Wang, Ru Huang, Meng Li (Peking University). Venue: ICCAD '24 (IEEE/ACM International Conference on Computer-Aided Design), 27-31 Oct 2024, DOI 10.1145/3676536.3676741. Preprint arXiv:2408.10284v1. Links: arxiv.org/abs/2408.10284, arxiv.org/html/2408.10284. Code: https://github.com/PKU-SEC-Lab/AdapMoE (licence not stated).

## The problem, in one paragraph
Offloaded MoE inference on edge devices is dominated by on-demand loading, which is serialized with expert selection and compute (Section 1, Section 3). AdapMoE attacks it with three parts: adaptive gating (use one expert instead of two when a sensitivity test says it is safe), prefetching of the next 2 to 3 layers, and a per-layer cache budget. Only the first part changes outputs.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 4090 and RTX A6000 (Section 6) | RTX 4070, 12 GB |
| CPU, RAM | Not stated | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral-8x7B (4-bit, 4+2-bit with HQQ), Mixtral-8x22B (Section 6) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active |
| Batch | Single batch (Section 6) | 1 |
| OS, engine | Their own runtime with CUDA streams (Section 5); baseline Mixtral-offloading, Pre-gated MoE | Windows, llama.cpp |

## How it works
1. **Sensitivity gating (Section 4.2, Eqs. 3-8).** Top-1 is used alone when (1 - alpha)^2 * sum(diag(F)) <= T, where F is the Fisher information matrix averaged over samples and T is one global threshold (Eq. 8).
2. **Adaptive prefetch (Section 4.3).** The next 2 to 3 layers' gates are applied to the current activations, since adjacent layers' inputs are similar (Observation 2, Figure 3). The first layer uses an auxiliary gate trained with KL loss (Eq. 9).
3. **Adaptive cache sizing (Section 4.4, Eqs. 10-19).** Per-layer cache sizes are chosen by dynamic programming to minimise expected on-demand loads, subject to a total budget.
4. **Scheduling (Section 5, Algorithm 1).** Separate CUDA compute and communication streams. Experts already on the GPU run first. Experts on the CPU are split into tiles and computed as they arrive (Figure 6b).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Latency | about 1.35x lower on average | Mixtral-offloading (modified by them) | RTX 4090 | Figure 8, Section 6.3 |
| Ablation, per-token latency | baseline 0.392 s; gating only 0.313 s (1.25x); prefetch only 0.322 s (1.22x); all 0.288 s (1.36x) | | RTX 4090, 128 cached experts, 4-bit Mixtral | Table 2, Section 6.4 |
| Single-expert ratio | 24% of layers use one expert (conservative) | | | Section 6.3 |
| Prefetch accuracy | about 90% in most layers | | | Figure 9b |
| Activated experts | reduced by about 25% | | | Abstract |

## Lossless?
- **Adaptive gating (4.2): changes outputs.** For tokens that use one expert, the output is f1(x) instead of the weighted sum of two (Eq. 4). The paper says accuracy holds on MMLU and ARC-Challenge (Figure 7), but gives no token-identical claim.
- **Prefetch (4.3): not stated.** Implied output-neutral because it only changes what is loaded early, but not stated.
- **Cache sizing (4.4): not stated, implied neutral.** It decides residency.
- **Scheduling (5): not stated, implied neutral.** Tiled CPU compute changes the order of the sums within an expert. The paper does not discuss that.

## What transfers to us, and what does not
- **Adaptive gating: does not transfer under our rule.** It changes outputs, and the paper's accuracy evidence is on MMLU and ARC, not token-identical checks. Table 2 gives its 1.25x alone, which we cannot use.
- **Prefetch of 2 to 3 layers (4.3): transfers, lossless.** The next-layer gate applied to the current activations is a guess; a wrong one costs bandwidth only. Its 1.22x in Table 2 is on their system and baseline.
- **Cache sizing by DP (4.4): transfers in principle.** It needs per-layer hit statistics from our routing (E16). llama.cpp's cache is one budget across layers, so a per-layer split is a change to the cache, not a tuning knob.
- **Their CUDA streams and tiled CPU compute (5): partly.** llama.cpp already runs a CPU share of misses; a tile schedule is a change to that path. Summation order must be kept, or the change is not lossless.
- **Mixtral numbers: not ours.** They use 2 of 8 experts; we use 8 of 256. Their 24% single-expert ratio does not carry over.

## Idea candidates
1. **Lossless next-layer prefetch using the next gate on the current activations (L4 routing, L6 execution).** Mechanism: apply layers l+1 and l+2 gates to layer l's activations, load the predicted experts to the GPU cache. Build: a second gate evaluation per layer and a copy stream. Effect with our numbers: a full token reads 40 x 12 MiB = 480 MiB of routed experts, about 21 ms at 24 GB/s (15.7 ms at 32 GB/s), against 25 to 28 ms per token at 36 to 40 tok/s. Their prefetch alone gives 1.22x on Mixtral; on our numbers, the transfer ceiling is about 21 ms of 25 to 28 ms, so the gain is at most that share, and unknown until E17 measures the miss rate.
2. **Per-layer cache budget (L3 placement, L4 routing).** Mechanism: split our expert cache by layer using measured hit rates, not one LRU pool. Lossless. Effect: unknown; the paper's gain is not given per layer in text (Figure 9c only).

## Open questions
- Venue and DOI are given (ICCAD '24), but the paper's accuracy numbers are in Figure 7, not in the text.
- Whether the 1.35x headline includes gating is not clear (Section 6.3).
- Code licence not stated.
- The baseline was modified by the authors and is 2x faster than the public release (Section 6); a fair comparison is not possible from the text.
