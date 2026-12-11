# Fact-check: dali.md

Checked against the raw arXiv HTML text of 2602.03495v1 (3 Feb 2026). 21 claims checked: 17 confirmed, 2 wrong, 1 not in paper, 1 could not check. The speedups, the greedy algorithm, the cache algorithm and the breakdown numbers all match. The main error is Idea 3 and the "What transfers" bullet: the "35 to 51%" prefetch accuracy comes from Table 2, which lists the baselines (EdgeMoE, HybriMoE), not DALI. Idea 3's 125 ms bound also mixes units (0.39 ms is the whole 8-expert set, not one expert). The "AVX-512" claim is not in the paper.

| Claim (short) | Status | Correction | Where in paper |
|---|---|---|---|
| arXiv 2602.03495; built on KTransformers; code licence not stated | confirmed | "over 1,000 lines of C++ and 2,000 lines of Python" on KTransformers. No licence or code link in the text | Sec 5 |
| GPU RTX 3090 24 GB | confirmed | | Sec 6.1 (5) |
| CPU EPYC 7532, "16 cores / 32 threads used", 256 GB DDR4 | confirmed | Machine has 64 cores; 16 cores / 32 threads were set for all frameworks | Sec 6.1 |
| Models: DeepSeek-V2-Lite-Chat (64 + 2 shared, top-6), Qwen3-30B-A3B (128, top-8), Mixtral-8x7B (8, top-2) | confirmed | Layers 27, 48, 32 | Table 3 |
| Batch "sweeps 4 to 64 (Table 2, Fig 12, Fig 17)" | could not check | Table 2 spans 8 to 64; Fig 17 uses batch 4; the Fig 12 range is in a figure, not in the text | Table 2, Fig 17 |
| Greedy: minimise max(T_gpu, T_cpu), sort by abs time difference, GPU if it keeps GPU total <= CPU total, skip zero workload, warm-up profile | confirmed | Rule is T_gpu + gpu_time <= T_cpu + cpu_time | Sec 4.1, Eqs 3 to 9, Alg 1 |
| Opt_plan overhead 55% vs greedy 4.5% of run time | confirmed | Fig 15 shows greedy 1.70x faster than Opt_plan; Sec 4.1 says "5%" | Sec 6.3, Fig 15 |
| Residual prefetch: add res_vec to hidden state, pass through next layer's gate, prefetch top-k | confirmed | | Sec 4.2, Eqs 10, 11 |
| Residual vector = mean hidden-state difference over 1K WikiText sequences | confirmed | | Sec 4.2, 6.1 |
| Cache: window score sum, every window top u_size CPU experts replace lowest u_size GPU experts | confirmed | Scores reset to zero after each window | Sec 4.3, Alg 2, Fig 11 |
| Cached experts cost zero transfer in the scheduler | confirmed | | Sec 4.3 |
| Decode 3.97x vs llama.cpp, 2.16x vs KTransformers | confirmed | Also 1.48x vs MoE-Lightning, 1.32x vs HybriMoE | Sec 6.2, Fig 12 |
| Prefill 7.62x vs llama.cpp (DeepSeek) | confirmed | | Sec 6.2, Fig 13 |
| Greedy 23% better than HybriMoE assignment | confirmed | Greedy 4.42x vs naive, HybriMoE 3.58x | Sec 6.3, Fig 14 |
| Cache 1.23x vs HybriMoE score update at batch 4 | confirmed | Baseline is HybriMoE, not LRU; hit rates vs LRU are in Fig 17b | Sec 6.3, Fig 17 |
| Breakdown: assignment 4.1x, prefetch 9%, cache 38% vs Naive | confirmed | Cache ratio 25% | Sec 6.3, Fig 19 |
| Prefetch accuracy Qwen 93.3% vs 77.6% (HybriMoE) | confirmed | Averages over four downstream tasks; DeepSeek 79.5% vs 72.6% | App A.3, Table 5 |
| "Their accuracy numbers (Table 2: 35 to 51% for top-1 at batch 8 to 64)" | wrong | Table 2 is the motivation table for the baselines. HybriMoE top-1: 32.7 to 40.6% (DeepSeek), 46.8 to 53.4% (Mixtral). EdgeMoE top-1: 11.8 to 35.3%, 25.4 to 30.9%. DALI's own accuracy is in Fig 16b (no numbers) and Table 5 | Sec 3.2, Table 2 |
| "Their CPU side runs 16 cores with AVX-512" | not in paper | No mention of AVX anywhere; the paper only says 16 cores / 32 threads | Sec 6.1 |
| Lossless: not stated, speed/hit rate/prefetch accuracy only | confirmed | No equivalence test found | Whole paper |
| "At batch 1 the accuracy is not stated" | confirmed | Smallest batch in Table 2 is 8 | Table 2 |
| Idea 3 arithmetic: 8 x 40 x 0.39 ms = about 125 ms | wrong | Product is right (124.8) but 0.39 ms is the copy time for the whole 12 MiB layer set (8 experts), not one expert. Per expert about 0.05 ms; the bound would be 40 x 0.39 = 15.7 ms. Also uses the wrongly attributed "35 to 51%" | Idea 3 |
| Idea 3 / bullet: 12 MiB / 32 GB/s = 0.39 ms | confirmed | Arithmetic correct for the full set | Idea 3 |

Extra facts: Fiddler is 14.3x slower than DALI on average (Sec 6.2). PCIe transfer is up to 78.1% of total time under hybrid execution (Fig 5, Sec 3.2). Best prefetch size on Mixtral is 1 (Sec 6.4), which weakens a "prefetch 8 experts" reading.
