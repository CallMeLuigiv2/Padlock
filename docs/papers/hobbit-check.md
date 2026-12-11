# hobbit.md fact-check (arXiv 2411.01433 v2, raw HTML)

Verdict: 24 claims checked. 20 confirmed (one with a caveat), 4 wrong, 0 not in paper, 0 could not check. Speedups, thresholds, the scorer, the cache equation and the lossy parts all match. Errors: the RTX 4090 host hardware IS stated; two section numbers are wrong; the 4.69-8.68% cache figure is for the full 4-term mixed-precision policy and not for a lossless subset (idea 1 relies on it); the LRU comparison itself is correct. Idea arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| RTX 4090 host CPU/RAM "not stated" | **wrong** | 24 GB GPU, 256 GB CPU memory, 64 CPU cores, PCIe 4.0 (32 GB/s theoretical); Orin has 32 GB unified memory, 12 cores | Sec 5.1 |
| GPU RTX 4090 and Jetson AGX Orin; Mixtral-8x7B, Phi-MoE; batch 1 | confirmed | | Sec 5.1 |
| Baselines Llama.cpp, MoE-Offloading, MoE-Infinity, Fiddler | confirmed | also Transformers and DeepSpeed (six total) | Sec 5.1 |
| Scorer: score = sum of normalised gating weights of higher-ranked experts; top-1 scores 0 | confirmed | | Sec 3.2, Eq 2 |
| T1 = 0.6, T2 = 0.9 for Mixtral, cited as Section 4 | **wrong (section)** | values are right; they are in Sec 3.2 (Fig 5b): 67% high, 30% low, 3% skip | Sec 3.2 |
| Scorer used only on a cache miss | confirmed | | Sec 3.2, Fig 6 |
| Prefetch: gate input predicts next p layers, "Stacking Computer" in parallel, predicted experts masked from eviction | confirmed | | Sec 3.3 |
| "Recommended p = 1 to 3 (Section 5.4)" | **wrong (section)** | Sec 5.4 is the CPU assistant; the recommendation is in 5.5.2 | Sec 5.5.2 |
| Prefetch accuracy about 96% next layer, about 90% two/three ahead | confirmed | it is top-1 expert accuracy, Mixtral only | Sec 3.3, Fig 7b |
| Cache policy: weighted sum of LRU, LFU, LHU, FLD; weights tuned on calibration data | confirmed | | Sec 3.4, Eq 3 |
| Miss penalty C vs (B_l/B_h)C; int4 vs fp16 is 4x | confirmed | | Sec 3.4 |
| Orin decode 13.0x (Mixtral), 18.9x (Phi-MoE) vs Llama.cpp, int8 | confirmed | | Sec 5.2, Fig 14a,b |
| 4090 decode 3.21x/3.29x vs MoE-Offloading; 2.30x/3.92x vs MoE-Infinity | confirmed | Mixtral/Phi-MoE | Sec 5.2, Fig 14c,d |
| With CPU: 1.31x vs Llama.cpp (Mixtral); 0.99x vs Fiddler | confirmed | Phi-MoE: 1.42x, 1.46x | Sec 5.4, Fig 15 |
| Dynamic loading ablation 1.19x-1.57x | confirmed | | Sec 5.5.1, Fig 16 |
| Prefetch ablation: about 10% lower prefill; decode about 1.05x with float16+int4 | confirmed | float16 alone only 1.01x (Mixtral), slight loss on Phi-MoE | Sec 5.5.2, Fig 17 |
| Cache miss penalty down 4.69%-8.68% "vs LRU" | confirmed (with caveat) | numbers are right, but they are for the FULL policy including LHU, which needs low-precision copies. Also 2.13-4.19% vs LFU, the best baseline | Sec 5.5.3, Fig 18a |
| Accuracy drop no more than about 1% (GSM8K, TruthfulQA) | confirmed | | Sec 5.3, Table 3 |
| Skipping: 10% skip raises PPL by over 1% | confirmed | | Sec 2.2, Fig 3b |
| Lossless split: mixed precision and skipping lossy; cache policy a residency decision | confirmed | the paper makes no lossless claim; LHU depends on mixed precision | Sec 3.2-3.4 |
| Prefetch "output effect not stated" | confirmed | paper preloads experts "with different precision levels" | Sec 3.3 |
| Code not stated | confirmed | no repo link in the page | n/a |
| Idea 1: "paper reports 4.69-8.68% lower miss penalty" as support for FLD+LRU+LFU | **wrong (attribution)** | the figure belongs to the 4-term policy, not to a lossless 3-term one; paper does not isolate FLD | Sec 5.5.3 |
| Idea 1 arithmetic: 5% of 480 MiB = 24 MiB, about 1 ms at 24 GB/s | confirmed | 24 MiB/24 GB/s = 1.05 ms | n/a |
