# Fact-check: cpu-gpu-collaborative-cache.md

Checked against the raw arXiv HTML text of 2512.16473v1 (18 Dec 2025). 23 claims checked: 20 confirmed, 2 wrong, 0 not in paper, 1 could not check. All the headline numbers (4.8, 10.4, 4.4x, 4.3x, 1.6x, Table III) match. The errors are in the "Lossless?" section (the paper does claim no accuracy trade-off) and in the statement that the paper reports only eviction-policy comparisons (it also compares cache shapes and thread counts). Several section numbers are slightly off, noted below.

| Claim (short) | Status | Correction | Where in paper |
|---|---|---|---|
| arXiv 2512.16473 v1, ASP-DAC 2026 | confirmed | Authors: En-Ming Huang, Li-Shang Lin, Chun-Yi Lee | Header |
| Code licence not stated | confirmed | Code link: github.com/elsa-lab/MoE-CPU-GPU-Collaborative-Inference; no licence in paper | Abstract |
| Table I: about 28 ms comm vs 0.3 ms GPU compute | confirmed | Table I title says "Mixtral 8x7B FFN" | Table I |
| RTX 4090 24 GB, Threadripper 7960X 24 cores, RAM not stated | confirmed | PCIe 4.0 x16; RAM speed absent | Sec IV-A |
| Mixtral 8 experts top-2 340 MB; Phi-3.5-MoE 16 experts top-2 152 MB | confirmed | Also 88 GB and 79 GB model size | Table II |
| Single request, no batch value | confirmed | | Sec IV-A, abstract |
| Built on mistral-inference | confirmed | Text says "official MistralAI repository"; section is III-C, not III | Sec III-C |
| Steps 1 to 3: cache check, hit on GPU, miss to CPU, background post-fetch, layers past coverage all on CPU | confirmed | | Sec III-A, Fig 4 |
| 56 slots on 24 GB, 4-way gives 14 indexes; S and N formulas | confirmed | About 5 GB for non-expert parts | Sec III-B |
| LRU slightly beats FIFO | confirmed | Fig 6(a) | Sec IV-D |
| LRU beats random by 5 to 15% on Mixtral | confirmed | It is hit probability, and "random" is a fixed static set computed by formula | Sec IV-D, Fig 6 |
| Two CUDA streams so attention output does not wait behind weights | confirmed | Dual copy engine | Sec III-C |
| Peak tokens/s 4.8 (Mixtral), 10.4 (Phi-3.5-MoE) | confirmed | | Sec I, V |
| 4.4x Mixtral, 4.3x Phi vs "prefetching baseline" | confirmed | Baseline is Pre-gated MoE, and its speed is estimated by assuming perfect compute-communication overlap, not measured. 4.4x/4.3x are at 24 cores | Sec I, IV-B |
| About 1.6x vs Fiddler | confirmed | Paper adds that Fiddler does poorly on Phi-3.5 (profiling, exponential decision cost) | Sec IV-B |
| vs CPU only: +15 to 35% (Mixtral), +50 to 250% (Phi) | confirmed | Section is IV-B, not IV-C | Sec IV-B |
| GPU compute vs comm 0.25 ms vs 28.02 ms | confirmed | | Table III |
| CPU expert time 44.12 / 15.76 / 7.34 ms at 1 / 8 / 24 threads | confirmed | | Table III |
| "Per Mixtral layer" wording for Table III | could not check | Paper says "Expert computation" and "Mixtral 8x7B FFN" (Table I); whether one expert or the two selected is not clear | Table I, III |
| Lossless: "Not stated ... says nothing about output equality" | wrong | Paper claims "without accuracy trade-offs" and "maintained compatibility and accuracy". It gives no equality test or accuracy table, so the note's need for its own token-identical test stands | Sec I, II-A |
| "They report only LRU vs FIFO vs random (Fig 6)" so set-associative layout gives no gain | wrong | Paper also compares cache shapes (index, ways) and thread counts in Fig 5 and says many-way layouts win at 8 to 24 cores and few-way layouts at 1 to 4 cores, e.g. (29,2) caps near 2.2 tok/s | Sec IV-C, Fig 5 |
| Arithmetic: 28.02 / 0.25 is about 112 | confirmed | 112.1 | Table III |
| Arithmetic: 12 MiB / 8 = 1.5 MiB per expert; 0.39 ms copy of 12 MiB at 32 GB/s | confirmed | Consistent with the 12 MiB set per layer (writer's figures, not the paper's) | What transfers |
| Paper does not break out the gain of two streams or post-fetch | confirmed | No ablation found | Whole paper |

Extra facts worth keeping: the paper's Fiddler complaint is an O(N x 2^N) decision cost (Sec II-A); expert reuse across consecutive tokens is 30 to 50% (Fig 2, Sec I) and 40 to 60% for at least one expert (Sec II-B).
