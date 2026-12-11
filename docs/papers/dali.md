# DALI: Workload-Aware Offloading for Efficient MoE Inference on Local PCs

> Note written by Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2602.03495), read through a summarizing fetch. The fetch returned a condensed account with section, equation and table numbers, not the raw text. Numbers need a check against the HTML before use.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `dali-check.md` disagrees with this note, the check wins.

## Citation
arXiv 2602.03495. Links: abstract https://arxiv.org/abs/2602.03495, full text https://arxiv.org/html/2602.03495. Code licence and language: not stated in the summary. The paper builds on KTransformers (Sec. 5).

## The problem, in one paragraph
On a local PC, the expert workload changes between prompts and between tokens, so a fixed offloading plan goes stale. DALI decides per layer which experts run on GPU and which on CPU (greedy assignment), prefetches the next layer's likely high-workload experts, and replaces the GPU cache by workload score instead of by recency.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 3090, 24 GB (Sec. 6.1) | RTX 4070, 12 GB |
| CPU, RAM | AMD EPYC 7532, 16 cores / 32 threads used, 256 GB DDR4 (Sec. 6.1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | DeepSeek-V2-Lite-Chat (64 + 2 shared, top-6); Qwen3-30B-A3B (128 routed, top-8); Mixtral-8x7B (8, top-2) (Table 3) | Qwen4-35B-A3B, 256 experts, top-8 |
| Batch | sweeps 4 to 64 (Table 2, Fig. 12, Fig. 17) | 1 |
| OS, engine | not stated; built on KTransformers (Sec. 5) | Windows, llama.cpp |

## How it works
1. Greedy assignment (Sec. 4.1, Eqs. 3 to 9, Algorithm 1): place each expert on GPU or CPU to minimize max(T_gpu, T_cpu). Sort by |t_gpu - t_cpu| descending; put an expert on GPU if that does not push the GPU side past the CPU side. Zero-workload experts skipped. Timings come from a warm-up profile. The optimal plan (Opt_plan) costs 55% of the run time; greedy costs 4.5% (Sec. 6.3, Fig. 15).
2. Residual-based prefetch (Sec. 4.2, Eqs. 10 to 11): add a per-layer residual vector to the current hidden state, pass it through the next layer's gate, and prefetch the top-k predicted experts. The residual vector is the mean hidden-state difference over 1K WikiText sequences (Sec. 6.1).
3. Workload-aware cache (Sec. 4.3, Algorithm 2, Fig. 11): workload scores summed over a sliding window of w_size tokens; every window, the top u_size CPU experts replace the u_size lowest-scoring GPU experts.
4. Cached experts cost nothing to transfer in the greedy scheduler (Sec. 4.3).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Decode speedup, average | 3.97x | llama.cpp | RTX 3090 | Sec. 6.2, Fig. 12 |
| Decode speedup, average | 2.16x | KTransformers | RTX 3090 | Sec. 6.2, Fig. 12 |
| Prefill speedup (DeepSeek), average | 7.62x | llama.cpp | RTX 3090 | Sec. 6.2, Fig. 13 |
| Greedy vs HybriMoE assignment | 23% better | HybriMoE | RTX 3090 | Sec. 6.3, Fig. 14 |
| Cache policy at batch 4 | 1.23x | HybriMoE score update | RTX 3090 | Sec. 6.3, Fig. 17 |
| Breakdown | assignment 4.1x, prefetch about 9%, cache about 38% | Naive | RTX 3090 | Sec. 6.3, Fig. 19 |
| Downstream prefetch accuracy, Qwen | 93.3% vs 77.6% (HybriMoE) | HybriMoE | RTX 3090 | App. A.3, Table 5 |

## Lossless?
Not stated. The paper reports speed, hit rate and prefetch accuracy only. Moving an expert between CPU and GPU changes the summation order, as with Fiddler. The summary gives no token-identical test. Our own check is needed.

## What transfers to us, and what does not
- **Greedy per-layer assignment.** Holds in form. The paper's gains are at batch 4 to 64. At batch 1, our choice is 8 experts per layer, and a sort-and-greedy rule over 8 items is cheap. Whether the rule beats our simple rule is unknown.
- **Residual-based prefetch.** Holds in principle: we have an MTP draft layer, which is a related guess of the next token. Their accuracy numbers (Table 2: 35 to 51% for top-1 at batch 8 to 64) are for batches of many tokens. At batch 1 the accuracy is not stated.
- **Workload-aware cache.** Holds in principle. Our cache is LRU. A score with decay of 0.9 (HeteroMoE, Eq. 6) is an alternative. The paper's 1.23x is at batch 4 against their own baseline, not LRU.
- **Their models.** 64 to 128 experts with 8 or fewer active. Our 256 experts with 8 active means each expert is hit less often, so the cache gains are likely smaller.
- **Their CPU side** runs 16 cores with AVX-512 and a 256 GB host. Our CPU is 12 cores with AVX2.

## Idea candidates
1. **Greedy per-layer GPU-or-CPU split for the 8 active experts (L3, L6).** Mechanism: sort by time difference, assign to whichever side keeps the max lowest. Build: a small function next to llama.cpp's MoE scheduling. Expected effect: unknown at batch 1; the paper's 23% gain over HybriMoE is at batch 4 to 64 and is not transferable without our numbers.
2. **Workload-score cache with decay (L3, L4).** Mechanism: score experts by a decayed sum of recent use, and replace the lowest. Build: a score table in the cache code. Expected effect: unknown until E16 measures our hit rate under LRU versus this score. Do not claim the paper's 1.23x.
3. **Next-layer expert prefetch from a residual-corrected hidden state (L4, L6).** Mechanism: predict layer L+1's experts from layer L's hidden state, and copy them during attention. Build: a predictor plus a copy stream. Expected effect, with our numbers: a correct prefetch saves one copy of about 0.39 ms per expert at 32 GB/s spec. With 8 experts per layer and 40 layers, a perfect predictor would save up to 8 x 40 x 0.39 ms, about 125 ms per token, which is an impossible upper bound. At the paper's top-1 accuracy of 35 to 51%, the saving is unknown for us and depends on E16.

## Open questions
- The per-token hit rate at batch 1 for our model (E16).
- Does the residual-corrected predictor work on a 256-expert router?
