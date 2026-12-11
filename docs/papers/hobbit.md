# HOBBIT: A Mixed Precision Expert Offloading System for Fast MoE Inference

> Note written by Claude Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2411.01433, v2).
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `hobbit-check.md` disagrees with this note, the check wins.

## Citation
Peng Tang, Jiacheng Liu, Xiaofeng Hou, Yifei Pu, Jing Wang, Pheng-Ann Heng, Chao Li, Minyi Guo (Shanghai Jiao Tong University; Chinese University of Hong Kong). Venue: not stated (arXiv:2411.01433v2, 6 Nov 2024). Links: arxiv.org/abs/2411.01433 and arxiv.org/html/2411.01433. Code: not stated.

## The problem, in one paragraph
On-demand expert loading dominates decode time when experts do not fit in GPU memory. HOBBIT loads a missed expert at lower precision (int4 for float16 models) or skips it, and prefetches several layers ahead. Most of its gains come from the lower-precision and skipping parts, which change outputs. Its lossless parts (prefetch, a cache policy) are the ones we can use.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 4090 (Section 5.1), Jetson AGX Orin | RTX 4070, 12 GB |
| CPU, RAM | Not stated for the RTX 4090 run; Orin is its own SoC | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral-8x7B, Phi-MoE (Section 5) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active |
| Batch | 1 (Section 5) | 1 |
| OS, engine | Llama.cpp, MoE-Offloading, MoE-Infinity, Fiddler as baselines (Section 5) | Windows, llama.cpp |

## How it works
1. **Expert scorer (Section 3.2, Eq. 2).** For the top-K experts, rank by gating weight and compute an "unimportance" score: the sum of gating weights of higher-ranked experts. Threshold T1 chooses high or low precision; T2 chooses skipping. For Mixtral: T1 = 0.6, T2 = 0.9 (Section 4). Used only on a cache miss.
2. **Prefetch (Section 3.3).** The current layer's gate input predicts experts for the next p layers. A "Stacking Computer" evaluates the p gates in parallel. Predicted experts are protected from eviction and loaded at their precision. Recommended p = 1 to 3 (Section 5.4).
3. **Cache policy (Section 3.4, Eq. 3).** A weighted sum of LRU, LFU, LHU (least high-precision frequently used, new) and FLD (farthest layer distance). Weights are tuned on calibration data to minimise miss penalty.
4. **Miss penalty model (Section 3.4).** A high-precision miss costs C; a low-precision miss costs (B_l/B_h) C. Int4 against float16 is a 4x ratio.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Decode, Mixtral-8x7B int8 | 13.0x | Llama.cpp | Jetson AGX Orin | Figure 14a,b |
| Decode, Phi-MoE int8 | 18.9x | Llama.cpp | Jetson AGX Orin | Figure 14a,b |
| Decode, Mixtral float16 | 3.21x vs MoE-Offloading; 2.30x vs MoE-Infinity | | RTX 4090 | Figure 14c,d |
| Decode, Phi-MoE float16 | 3.29x vs MoE-Offloading; 3.92x vs MoE-Infinity | | RTX 4090 | Figure 14c,d |
| With CPU, Mixtral | 1.31x vs Llama.cpp; 0.99x vs Fiddler | | RTX 4090 + CPU | Figure 15 |
| Dynamic loading ablation | 1.19x to 1.57x | | | Figure 16 |
| Prefetch ablation | about 10% lower prefill; decode about 1.05x (float16 + int4) | | | Figure 17 |
| Cache policy | miss penalty down 4.69% to 8.68% vs LRU | | | Figure 18a |
| Accuracy | drop of no more than about 1% (GSM8K, TruthfulQA) | | | Table 3, Section 5.3 |

## Lossless?
- **Mixed precision (Eq. 2, T1): changes outputs.** A missed expert runs at int4 or int2. The paper gives no output-equality claim.
- **Skipping (T2): changes outputs.** The paper says a 10% skip rate raises perplexity by more than 1% (Section 2.2, Figure 3b).
- **Prefetch: output effect not stated directly.** A prefetched expert may be loaded at low precision, so the output can change. The paper does not separate this.
- **Cache policy (Eq. 3): lossless on its own.** It decides residency; it can affect outputs only indirectly, because misses trigger lower-precision loads.

## What transfers to us, and what does not
- **Prefetch of p = 1 to 3 layers (3.3): transfers, if loaded at full precision.** Its accuracy numbers (about 96% for the next layer, about 90% two to three layers ahead, Figure 7b) were measured on its models; for us they are unknown.
- **Cache policy (3.4): transfers as a lossless policy.** The LHU term needs low-precision copies, which we do not have. LRU, LFU and FLD (distance from the current layer) are lossless and can be tested.
- **Mixed precision and skipping: do not transfer.** Our rule is lossless only.
- **Their RTX 4090 speed-ups: not ours.** Their baseline is MoE-Offloading or MoE-Infinity with float16 experts, not llama.cpp with Q-quantized experts. The large Orin numbers are against Llama.cpp on a Jetson, a different machine.
- **Expert size.** The paper's experts are for Mixtral and Phi-MoE. Ours are about 1.5 MiB each (assumed from 12 MiB per layer for 8 active experts).

## Idea candidates
1. **Lossless cache eviction with distance-from-layer term (L3, L4).** Mechanism: among the lossless terms, add FLD (layer distance) to LRU and LFU. Lossless. Build: an eviction score in the expert cache. Effect: the paper reports 4.69% to 8.68% lower miss penalty vs LRU (Figure 18a), so the effect is a few percent of miss cost. With our 480 MiB per token miss traffic at full miss, 5% of the penalty is about 24 MiB, about 1 ms at 24 GB/s. Small, and the paper's own number is on other models.
2. **Next-layer prefetch at full precision (L4, L6).** Same as the other papers: lossless, and the expected gain depends on our predictor accuracy, unknown.

## Open questions
- Code licence and availability not stated.
- Prefetch output effect not separated from precision in the text.
- The paper's accuracy table covers two benchmarks only (Section 5.3); no perplexity for the final system.
- The Orin results are not comparable to our desktop.
