# promoe.md fact-check (arXiv 2410.22134 v3, raw HTML)

Verdict: 24 claims checked. 22 confirmed (one with a caveat), 2 wrong, 0 not in paper, 0 could not check. All headline speedups, hardware and the lossless split match. Problems: the 58.3% token-based accuracy is attributed to QW-2 and to Section 4.3 but the paper gives it as an unattributed average in 4.2; the stride-prefetch distance is stated loosely; and (the caveat) the 84.7% accuracy is used in the idea arithmetic without the paper's own 5% drop for stride prefetching. Arithmetic is otherwise correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| Headline 2.20x prefill / 2.07x decode average | confirmed | up to 3.21x / 5.02x | Abstract, Sec 1 |
| llama.cpp decode 1.49x vs static, 1.09x (up to 1.17x) vs LRU | confirmed | | Sec 7.2, Fig 11 |
| llama.cpp prefill 1.36x vs static, 2.12x vs LRU | confirmed | | Sec 7.2, Fig 11 |
| transformers decode 1.47x static, 1.31x LRU | confirmed | | Sec 7.2, Fig 10 |
| Caching 50% of DS-1 leaves over 60% of time loading | confirmed | intro: "over 60% of total inference time"; Sec 2.2: 60.4% blocking in decode (82.7% prefill) | Sec 1; Sec 2.2, Figs 3-4 |
| PCIe 23.9 GB/s measured, PCIe 4.0 x8 | confirmed | | Sec 2.2 |
| Predictor accuracy 84.7% average (DS-1, QW-2) | confirmed | but Sec 4.4 says accuracy drops about 5% under stride prefetching; the note's idea 1 uses 84.7% unadjusted | Sec 4.3, Fig 8; Sec 4.4 |
| Token-based predictor 58.3% "(QW-2)" | **wrong** | 58.3% is "average accuracy of the token-based predictor", no model named; it is in Sec 4.2, not 4.3 | Sec 4.2, Fig 8 |
| Skip-based predictor 66.9% on QW-2 | confirmed | in Sec 4.2 | Sec 4.2 |
| MLP per layer, about 2M parameters, 9:1 split, training under 1-2 h on one GPU | confirmed | | Sec 4.3, 6.3 |
| Predictor on CPU, about 200 us, overlapped with GPU | confirmed | | Sec 4.4 |
| Stride prefetch "predicts one layer ahead" | **wrong / unclear** | Paper: stride prefetch "increases the prediction distance by 1" relative to layer-wise prefetch; it does not say the distance is one layer. Idea 1 ("layer l+1 from layer l's input") may be one layer short | Sec 4.4, Fig 7c |
| Cache: per-layer LRU, contiguous pre-allocation, prefetch access delays eviction | confirmed | | Sec 6.1 |
| Reordered inference: cached first, then in-flight; outputs summed so order interchangeable | confirmed | paper does not mention floating-point order | Sec 5.3 |
| Two-priority queue, single worker, precise (high) vs speculative (low) | confirmed | | Sec 5 intro, Alg 1-2 |
| Chunking: three chunks (three linear layers); CUDA copies cannot be preempted | confirmed | | Sec 5.1 |
| Early preemption: hook after gate clears that layer's low-priority tasks | confirmed | | Sec 5.2 |
| Ablation prefill 1.27x (early preemption), 2.39x (reordered) | confirmed | speedups over LRU baseline, transformers | Sec 7.3, Fig 12 |
| Hardware RTX 4090 24 GB, i9-14900K, 128 GB; batch 1 default, swept to 4 | confirmed | | Sec 7.1, 7.5 |
| INT4 for QW-2 and Mixtral, FP16 for DS-1/DS-2/QW-1 | confirmed | | Sec 7.1 |
| Quote "equivalent to the original model" | confirmed | in Sec 8 Related Work | Sec 8 |
| Lossless split (prefetch, cache, preemption lossless; reordering flagged) | confirmed | paper claims no accuracy loss for all; note's caution on reordering is the note's own | Sec 8 |
| Idea 1 arithmetic: 15% of 480 MiB = 72 MiB, about 3 ms at 24 GB/s; 200 us about a third of 0.65 ms | confirmed | 72 MiB/24 GB/s = 3.1 ms; 25-27.8 ms / 40 layers = 0.63-0.69 ms | n/a |
| Hit rate of final pipeline not reported | confirmed | paper reports critical-path loading time, not hit rate | Sec 7.4 |
