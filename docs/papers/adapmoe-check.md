# adapmoe.md fact-check (arXiv 2408.10284 v1, raw HTML)

Verdict: 25 claims checked. 22 confirmed, 1 wrong, 2 not in paper, 0 could not check. Numbers, Table 2 and equations match. The one error is the Lossless section: the paper DOES state that AdapMoE without adaptive gating gives identical output to the baseline, but the note says "not stated" for prefetch, cache and scheduling. Also the note leaves out that the models are quantized (HQQ 4-bit and 4+2-bit), and "single batch" and the code URL are not in the paper text. Arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| Venue ICCAD '24, 27-31 Oct, DOI 10.1145/3676536.3676741 | confirmed | | Front matter |
| Code URL github.com/PKU-SEC-Lab/AdapMoE | not in paper | no repo link in the HTML | n/a |
| GPUs RTX 4090 and A6000; Mixtral-8x7B and 8x22B (8x22B on A6000) | confirmed | | Sec 6.1 |
| Host CPU/RAM not stated | confirmed | | n/a |
| Models "4-bit, 4+2-bit with HQQ" | confirmed | 4+2 = attention 4-bit, MoE blocks 2-bit. These quantized models are the paper's baseline setting, not a change AdapMoE makes | Sec 6.3 |
| "Single batch (Section 6)" | not in paper | no batch-size statement found | n/a |
| Sensitivity gating: top-1 only if (1-alpha)^2 x sum diag(F) <= T, one global T | confirmed | | Sec 4.2, Eq 8 |
| F is Fisher information averaged over samples | confirmed | | Eq 6 |
| Prefetch next 2 to 3 layers using next gates on current activations | confirmed | | Sec 4.3, Obs 2 (Fig 3) |
| First layer: auxiliary gate trained with KL loss | confirmed | training is optional | Sec 4.3, Eq 9 |
| Cache sizes by dynamic programming (knapsack) under a total budget | confirmed | | Sec 4.4, 4.4.3 |
| Scheduling: GPU-resident experts first, CPU experts tiled and computed as tiles arrive; separate CUDA streams | confirmed | | Sec 5, Alg 1, Fig 6 |
| Latency about 1.35x lower on average vs Mixtral-offloading (modified) | confirmed | | Sec 6.3, Fig 8 |
| Table 2: baseline 0.392 s; gating 0.313 (1.25x); prefetch 0.322 (1.22x); all 0.288 (1.36x); 4090, 128 cached experts, 4-bit | confirmed | | Sec 6.4, Table 2 |
| 24% single-expert ratio (conservative) | confirmed | | Sec 6.3 |
| Prefetch accuracy about 90% in most layers | confirmed | | Sec 6.5, Fig 9b |
| Activated experts reduced by about 25% | confirmed | | Abstract |
| Baseline was modified and is 2x faster than public release | confirmed | | Sec 6.3 footnote, 6.4 |
| Lossless: adaptive gating changes outputs (f1(x) instead of weighted sum) | confirmed | | Sec 4.2, Eq 4 |
| Lossless: prefetch, cache sizing, scheduling "not stated" | **wrong** | Paper says the version without adaptive gating "was configured to ensure identical output consistency with the baseline offloading and Mixtral-offloading". So prefetch, cache sizing and scheduling together are stated output-identical | Sec 6.3 |
| Open question: whether 1.35x includes gating | confirmed as open | paper tests with and without gating; 24% ratio used for the gating version; still unclear which one the 1.35x is | Sec 6.3 |
| Tiled CPU compute may change summation order; paper does not discuss | confirmed | no discussion found | Sec 5 |
| Accuracy numbers only in Figure 7, not text (MMLU, ARC-Challenge) | confirmed | | Sec 6.2 |
| Idea 1 arithmetic: 480 MiB, about 21 ms at 24 GB/s, 15.7 ms at 32; 25 to 28 ms per token | confirmed | | n/a |
| Mixtral: 2 of 8 experts | confirmed | | Sec 2.1 |
