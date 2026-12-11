# ProMoE: Fast MoE-based LLM Serving using Proactive Caching

> Note written by Claude Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2410.22134, v3).
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `promoe-check.md` disagrees with this note, the check wins.

## Citation
Xiaoniu Song, Zihang Zhong, Rong Chen (corresponding), Haibo Chen (Shanghai Jiao Tong University; Zhejiang University). Venue: not stated (arXiv preprint, arXiv:2410.22134v3 [cs.DC], revised 1 Sep 2025). Links: abstract and full text at arxiv.org/abs/2410.22134 and arxiv.org/html/2410.22134; code at https://github.com/promoe-opensource/promoe (licence not stated).

## The problem, in one paragraph
LRU expert caches are reactive. A miss stops the GPU while the expert is copied over PCIe. The paper reports that caching 50% of DS-1 experts still left over 60% of decode time spent loading experts (Section 2.2, Figures 3-4). ProMoE adds a learned predictor that prefetches the next layer's experts while the current layer runs, and schedules the copies so that real misses are not blocked behind speculative ones.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 4090, 24 GB (Section 7.1) | RTX 4070, 12 GB |
| CPU, RAM | i9-14900K, 128 GB DRAM (Section 7.1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | DS-1, DS-2, QW-1, QW-2, Mixtral (Section 7.1) | Qwen4-35B-A3B |
| Batch | Default 1; swept to larger (Section 7.5) | 1 |
| OS, engine | transformers and llama.cpp (Section 7.2) | Windows, llama.cpp |

## How it works
1. **Predictor (Section 4.3, 6.3).** One two-layer MLP per layer (about 2M parameters), trained offline on layer inputs and gate outputs. Traces split 9:1 for training and evaluation. Training takes under 1-2 hours on one GPU.
2. **Stride prefetch (Section 4.4).** It predicts one layer ahead. The predictor runs on the CPU (about 200 us) alongside GPU inference.
3. **Cache (Section 6.1).** Per-layer LRU, pre-allocated as one contiguous region. A prefetch hit refreshes recency.
4. **Reordered inference (Section 5.3).** Cached experts run first, then experts still in flight, then unstarted ones.
5. **Two-priority prefetch queue (Sections 5, Algorithms 1-2).** A single worker drains it. High priority: precise misses from the gate. Low priority: speculative predictions.
6. **Chunked prefetch (Section 5.1).** Each expert is split into three chunks, one per linear layer, so a miss waits at most one chunk. CUDA async copies cannot be preempted midway.
7. **Early preemption (Section 5.2).** A hook after the gate flushes that layer's low-priority tasks and queues the needed experts at high priority.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Headline prefill / decode | 2.20x / 2.07x average | existing offloading | RTX 4090 | Abstract |
| llama.cpp decode | 1.49x avg vs static; 1.09x avg (up to 1.17x) vs LRU | | RTX 4090 | Figure 11, Section 7.2 |
| llama.cpp prefill | 1.36x avg vs static; 2.12x avg vs LRU | | RTX 4090 | Figure 11, Section 7.2 |
| transformers decode | 1.47x avg vs static; 1.31x vs LRU | | RTX 4090 | Figure 10, Section 7.2 |
| Predictor accuracy | 84.7% average across DS-1 and QW-2 | token-based 58.3%, skip-based 66.9% (QW-2) | | Figure 8, Section 4.3 |
| PCIe host-to-GPU | 23.9 GB/s measured | | PCIe 4.0 x8 | Section 2.2 |
| Ablation, prefill (transformers) | early preemption 1.27x; reordered inference 2.39x | | | Figures 12-13, Section 7.3 |

## Lossless?
- **Predictor and prefetch: lossless.** A wrong guess is loaded on demand and computed as usual (Section 7, implied). Only the timing changes.
- **Cache policy: lossless.** It decides residency only.
- **Reordered inference: not bitwise lossless.** It changes the order in which expert outputs are added (Section 5.3). The paper argues the order is interchangeable and does not discuss floating-point summation order. Under our rule, a changed order must be shown and checked by the token-identical test.
- **Quantization:** not a ProMoE step. The paper's baselines use FP16, and INT4 for QW-2 and Mixtral (Section 7.1). These are settings, not changes.
- No expert skipping and no retrained model output change; the paper says the computation is "equivalent to the original model" (Section 8). It reports no token-identical test.

## What transfers to us, and what does not
- **Stride predictor (4.3-4.4): transfers, lossless.** Its CPU cost (about 200 us per prediction) is paid while the GPU runs. Our MoE layers are about 0.65 ms each at 36 to 40 tok/s, so a 200 us predictor is a third of one layer. Whether it fits beside llama.cpp's threads is unknown.
- **Predictor training (6.3): needs our routing traces.** It is per model and per dataset. Our trace collection is E16, not yet done.
- **Chunked copies and early preemption (5.1-5.2): transfers.** These are about the copy queue, and we use llama.cpp's CPU share for misses instead. Whether a copy queue is needed depends on the CPU-share design.
- **llama.cpp numbers: the most relevant.** Versus LRU, decode gains only 1.09x on average (Figure 11). Our `--moe-cache-mib` cache is LRU, so the expected gain is small.
- **Their RTX 4090 and 128 GB host: not ours.** Our 12 GB and 32 GB RAM change which share is cached.

## Idea candidates
1. **Stride predictor with lookahead one layer, lossless (L4 routing, L6 execution).** Mechanism: predict layer l+1's experts from layer l's input; prefetch to the GPU cache; wrong guesses fall back to the CPU share. Build: a small predictor in llama.cpp (a per-layer table or the next gate applied early) and a prefetch stream. Effect with our numbers: a full miss costs 480 MiB per token (40 x 12 MiB), that is 21 ms at 24 GB/s. At 84.7% accuracy (their number, on their models), the bytes still missed are about 15% of 480 MiB = 72 MiB, about 3 ms at 24 GB/s. That is a ceiling on the saving, not a prediction for us. Unknown until E17/E16 measure our accuracy.
2. **Cache policy: pin predicted-next experts, not generic LRU (L3, L4).** Mechanism: a prefetch hit refreshes recency (Section 6.1). Lossless. Effect: unknown; their llama.cpp gain over LRU is 1.09x decode (Figure 11).

## Open questions
- Hit rate of the final pipeline is not reported (only predictor accuracy).
- Whether the 84.7% accuracy holds on Qwen4 is not stated.
- Summation-order effect of reordered inference is not discussed.
- CUDA stream use is not stated (Section 5).
- Code licence not stated.
