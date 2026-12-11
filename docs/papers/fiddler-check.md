# Fact-check: fiddler.md

Checked against the raw arXiv HTML text of 2402.07033 (v3, May 2025). 25 claims checked: 20 confirmed, 2 wrong, 3 not in paper, 0 could not check. The numbers (1.26x, 1.07x, 1.65x, 11.57x, the six hit rates, the 2 to 5x) all match. The two real errors are the "256 experts per layer" in the setting table and a unit slip in Idea 1 (12 MiB is the whole 8-expert set for a layer, not one miss). The ICLR venue and "top-2" are not in the paper text.

| Claim (short) | Status | Correction | Where in paper |
|---|---|---|---|
| Authors Kamahori, Gu, Zhu, Kasikci et al. | confirmed | Full list: Kamahori, Tang, Gu, Zhu, Kasikci (Tang omitted, covered by "et al.") | Title block |
| ICLR 2025 | not in paper | The HTML shows only "arXiv:2402.07033v3 [cs.LG] 01 May 2025"; no venue | Header |
| Code licence/language not stated | confirmed | Paper gives only github.com/efeslab/fiddler; no licence | Abstract |
| Env 1 GPU Quadro RTX 6000 24 GB; Env 2 RTX 6000 Ada 48 GB | confirmed | Table lists 24576 MiB and 49140 MiB | Table 1, Sec 4.1 |
| Env 1 Xeon Gold 6126 (48 core); Env 2 Xeon Platinum 8480+ (112 core) | confirmed | Core counts are as the paper labels them | Table 1 |
| Env 1 PCIe 3.0, Env 2 PCIe 4.0 | confirmed | Gen3 x16 and Gen4 x16 (paper writes 32 and 64 GB/s) | Table 1 |
| Mixtral-8x7B 16-bit, over 90 GB | confirmed | "over 90GB" is in the Introduction; 16-bit is in Sec 4.1 | Sec 1, 4.1 |
| "256 experts per layer in Table 1" | wrong | 256 experts in total (32 layers x 8 per layer). Table 1 also gives 56 and 125 experts fitting on the GPU | Table 1 text, Sec 4.1 |
| Mixtral has 8 experts per layer and top-2 | not in paper | 8 per layer is stated; "top-2" appears nowhere | Sec 4.1 |
| Batch: one request at a time | confirmed | "scenarios that serve a single request" (beam search runs several beams) | Sec 4.1 |
| llama.cpp b2956 baseline | confirmed | Also DeepSpeed-MII v0.2.3, Mixtral-Offloading | Sec 4.1 |
| Init: non-expert layers on GPU, popular experts fill the rest, ShareGPT calibration | confirmed | | Sec 3.1, 3.3, 3.4, 4.1 |
| Three execution scenarios | confirmed | | Sec 3.2, Fig 3 |
| Decision rule and latency model (GPU constant, CPU linear, constants set at init) | confirmed | | Sec 3.3, Algorithm 1 |
| AVX512_BF16 CPU kernel | confirmed | | Sec 3.4 |
| 1.26x single-batch tokens/s vs llama.cpp | confirmed | Average of 15 configs, both environments | Abstract, Sec 4.2, Fig 4 |
| TTFT 1.07x vs DeepSpeed-MII, 1.65x vs Mixtral-Offloading | confirmed | The abstract's long-prefill average is 1.30x. Text calls the TTFT figure "Figure 6"; its caption is Figure 5 | Sec 4.2, Fig 5 |
| Beam search 11.57x vs llama.cpp | confirmed | Only llama.cpp supports beam search | Sec 4.2, Fig 6 |
| Weight transfer 2 to 5x longer than GPU compute, "Env 1" | not in paper | 2 to 5x is right. The paper does not say which environment | App A, Fig 7 |
| Hit rate Env 1: 25.2 / 18.7 / 21.9% | confirmed | These are expected hit rates from a popularity ranking | App C, Fig 8 |
| Hit rate Env 2: 53.0 / 44.6 / 48.8% | confirmed | | App C |
| Gain "3 to 5 points" over random | confirmed | Paper: "approximately 3 to 5 percentage points" | App C |
| Quote "without modifying the model structure or accuracy" | confirmed | Exact wording is "Fiddler can achieve better performance without modifying the model structure or accuracy" | Sec 2.2 |
| No output-equivalence test in the paper | confirmed | None found | Whole paper |
| Open question: Figure 4 vs 6 numbering | confirmed | The text mislabels the TTFT figure as Figure 6 (caption is Figure 5) | Sec 4.2 |
| Arithmetic: 12 MiB / 57.6 GB/s = 0.22 ms; / 32 GB/s = 0.39 ms; saving 0.17 ms | confirmed | Arithmetic is right (0.218, 0.393) | Idea 1 |
| Arithmetic: 40 x 12 MiB = 503 MB; 3 to 5 points = 15 to 25 MB = 0.5 to 0.8 ms | confirmed | 15.1 to 25.2 MB, 0.47 to 0.79 ms | Idea 2 |
| Idea 1: "a miss costs 0.22 ms on CPU / 0.39 ms by copy", then "40 layers with 8 misses each" | wrong | 12 MiB is the per-layer set of 8 experts (the other notes use 1.5 MiB per expert). One miss would be about 0.027 ms CPU / 0.049 ms copy. The per-miss figures and the 8-miss multiplication cannot both hold | Idea 1 (not a paper claim) |

Not a claim, but worth knowing: the paper says Fiddler's CPU latency is linear in input size (Sec 3.3, App A), which the note states correctly.
