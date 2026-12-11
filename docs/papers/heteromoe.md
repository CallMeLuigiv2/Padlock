# HeteroMoE: Activation-Aware Balancing of Fused CPU and GPU Expert Execution for Offline MoE Inference

> Note written by Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2611.40668), read through a summarizing fetch. The fetch returned a condensed account with section, equation and table numbers, not the raw text. The fetch covered the first 100,000 of 115,938 characters; the last part (appendix tail) was not read. Numbers need a check against the HTML before use.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `heteromoe-check.md` disagrees with this note, the check wins.

## Citation
arXiv 2611.40668. Links: abstract https://arxiv.org/abs/2611.40668, full text https://arxiv.org/html/2611.40668. Code licence and language: not stated in the summary.

## The problem, in one paragraph
For offline MoE inference with large batches, the CPU and GPU both run experts, and the split decides the time of every MoE call. Additive per-expert cost models predict the CPU side badly, because a fused CPU call over many experts is much cheaper than the sum of single calls. HeteroMoE uses a roofline-style CPU cost and a transfer-plus-kernel GPU cost, and picks how many uncached experts to transfer to the GPU so that the CPU and GPU branches finish together.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | H100 80 GB (Sec. 6.1); RTX A6000 48 GB (Sec. 6.1) | RTX 4070, 12 GB |
| CPU, RAM | EPYC 9654, 96 cores, 1,152 GB (H100 server); Threadripper PRO 5995WX, 64 cores, 512 GB (A6000) (Sec. 6.1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | DeepSeek-R1 (256 routed, top-8); Kimi-K2 (384 routed, top-8); both Q4_K_M (Sec. 6.1) | Qwen4-35B-A3B, 256 experts, top-8 |
| Batch | 30 to 600 (Sec. 6.1, Fig. 15) | 1 |
| OS, engine | GCC 11.4, CUDA 12.6, PyTorch 2.6 (Sec. 6.1); built on KTransformers | Windows, llama.cpp |

## How it works
1. Each MoE call: sort uncached active experts by activation count; choose the transfer count m that minimizes max(t_cpu(m), t_gpu(m)), with prefix sums over all m (Sec. 4.2, Algorithm 1, Eq. 5).
2. CPU cost (Eqs. 1 to 2): roofline, the max of a memory term t_rd(N - m + theta m) and a compute term t_tok W(m), plus a fixed call overhead.
3. GPU cost (Eqs. 3 to 4): completion time of the last transfer combined with total kernel time.
4. Cache scores decay as s = 0.9 s_prev + c (Sec. 4.4, Eq. 6).
5. One GPU-to-host sync per layer. CPU task submitted first; transfers overlap GPU compute; up to 8 experts prefetched during attention (Sec. 4.3, 5.1).
6. Calibration by least squares, 6 minutes on H100 and 15 on A6000 (Sec. 4.2.2, 6.7.2).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Decode speedup, DeepSeek-R1, H100 | 1.88 to 2.78x at batch 30 and 80 | KTransformers | H100 | Sec. 6.2.1 |
| Decode speedup, DeepSeek-R1, H100 | 2.64 to 4.40x at batch 360 and 600 | HybriMoE | H100 | Sec. 6.2.1 |
| Decode speedup, A6000 | 1.73x and 1.93x at batch 30 and 80 | KTransformers | A6000 | Sec. 6.2.2 |
| Fused CPU call vs additive model | 68.7 ms actual vs 328 ms predicted (about 200 experts) | additive model | not stated | Sec. 3.4, Fig. 7 |
| Hottest-first transfer choice | at most 0.12% better than the best alternative | other transfer sets | H100 | Sec. 6.4 |
| Cost-model error, decode | +2.6% CPU, -2.8% GPU, -1.8% call | measured | H100 | Table 2 |
| CPU-GPU parallelism ablation | 1.53 to 1.68x (A6000), 1.56 to 1.66x (H100) | no parallelism | A6000, H100 | Sec. 6.5, Fig. 17 |
| Expert caching ablation | 12, 6, 3% (A6000); 21, 17, 13, 11% (H100) | no cache | A6000, H100 | Fig. 17 |
| Output-path kernel vs KTransformers | 1.00x and 1.03x at batch 30 and 80; 1.18x and 1.52x at 360 and 600 | KTransformers kernel | H100 | Sec. 5.3 |

## Lossless?
The paper says the only numerical difference from the KTransformers kernel is the order of floating-point summation, with relative L2 error below 3.5e-4 on the CPU branch (Sec. 5.3). Batched logits processing gives bitwise-identical scores (Sec. 5.4). Quality (AIME2024 pass@1 57.3% for both HeteroMoE and KTransformers; MTBench 95.0% for both) is reported in Table 4. This is not our token-identical test. A relative error of 3.5e-4 on a value can flip a greedy token, so our test must be run.

## What transfers to us, and what does not
- **The roofline CPU cost.** Holds for batch 1 too, and it is the most useful part. At batch 1 one expert is memory-bound on the CPU: our 12 MiB routed set per layer reads from RAM at 57.6 GB/s spec in about 0.22 ms. A single-expert call does not show the fused effect, but the model gives the right shape.
- **Fused CPU calls.** The paper's 68.7 ms vs 328 ms result (Sec. 3.4) is for about 200 experts at large batch. At batch 1, we have 8 experts per layer, so the gain is smaller. Whether llama.cpp already fuses them is unchecked.
- **Transfer-count choice m.** Holds in form. At batch 1 the prefix-sum search over 8 experts is trivial. Their hottest-first result (0.12%) says the order matters little, which may mean we can skip the sort.
- **Caching.** Their cache gains are 3 to 21%, at batch 30 and up. At batch 1 the cache is the same LRU we already have. Unknown for us.
- **Their measured speeds are from much larger PCs.** H100 and A6000 with PCIe 4.0 and 5.0. Our PCIe 4.0 x16 at spec 32 GB/s is the slowest link in this comparison.

## Idea candidates
1. **Roofline cost per layer for the CPU-or-copy choice (L6, L3).** Mechanism: pick the number of misses to copy versus compute on CPU per layer, minimizing max of the two branch times, using a roofline with our RAM and PCIe numbers. Build: a cost function and a timing table filled by the probe (W6). Expected effect with our numbers: at spec, a miss costs about 0.22 ms on CPU and 0.39 ms to copy (see Fiddler note). The best split for 8 misses per layer lies between all-CPU (8 x 0.22 = 1.8 ms) and all-copy (8 x 0.39 = 3.1 ms, when the copies overlap compute the time is lower). The real gain is unknown until E15a measures the PC's actual RAM and PCIe speeds.
2. **Measured constants per PC from a probe (W6, L1).** Mechanism: the paper fits its constants in 6 to 15 minutes; our probe could fit them in a short run. Build: part of the W6 probe. Expected effect: unknown; it makes the choice in idea 1 correct on each PC rather than on the spec sheet.

## Open questions
- What is the batch-1 behaviour of the cost model? The paper does not test batch 1.
- Does llama.cpp already fuse the CPU expert calls per layer?
- The last 15,938 characters of the paper were not read. Check the appendix.
