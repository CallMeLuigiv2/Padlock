# Check: moe-spec-bytes-best-draft.md (arXiv 2610.34440)

Verdict: raw HTML text of arXiv 2610.34440v1 (25 Oct 2026, Yuzheng Lan) was read and searched, including Table 1, Table 2, Sec 3 to 5 and App D and E. 34 claims checked: 26 confirmed, 6 wrong, 0 not in paper, 2 could not check. The measured numbers (reuse, r(2), u(2), re-read cost, eps, Nsight, best-k counts), equation numbers and the lossless verdict are right. The wrong items matter for the project (the sixth is the note listing Qwen3 as a CUDA model): (1) the note says the speculative runs use only an oracle draft, but App D.3 has a real-drafter run in which plain decoding won; (2) it says u(2) > r(2) for all four models on the 4070 Ti SUPER, but CUDA covers only three models; (3) it misstates what eps/(1-eps) bounds; (4) Eq. 10 omits its convexity condition; (5) the batch-1 citation is Sec 5, not Sec 2. The Idea-1 arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| Yuzheng Lan, ReClan AI Studio, arXiv:2610.34440v1, 2026 | confirmed | 25 Oct 2026 | title page |
| Code not public; "available from the author on request" | confirmed | Covers modified engines, benchmark, chosen ids, traces, timing files, Lean; licence is the arXiv one | Code and data availability |
| RTX 4070 Ti SUPER, 672 GB/s, 48 MiB L2; M4 Max 546 GB/s | confirmed | | Sec 2 |
| Models and (N,m): OLMoE 64/8, Qwen3 128/8, gpt-oss 32/4, DeepSeek-V2-Lite | confirmed | DSV2L: 64 routed, 6 per token, 2 shared | Sec 2; Sec 4.4 |
| Models on CUDA include Qwen3 | wrong | CUDA rows cover OLMoE, gpt-oss, DSV2L only; Qwen3 is Metal only. Engines were modified to deduplicate; quant formats Q8_0 / Q4_K_M / MXFP4 | Table 1; App D.2; App E |
| Batch 1 (Sec 2) | wrong | Batch one is stated in Intro and Limits (Sec 5), not Sec 2 | Sec 1; Sec 5 |
| llama.cpp release b11617 | confirmed | | References; App D.1 |
| Reuse rho(2): 0.363 / 0.480 / 0.492; uniform 0.125 / 0.0625 / 0.125 | confirmed | | Sec 2 |
| Reuse rho(9): 0.762 / 0.780 / 0.856 | confirmed | WikiText-103 test, layer mean | Sec 2, Fig 1 |
| r(2) 0.37 to 0.75 | confirmed | Rows also include MLX-LM, not only CUDA and Metal | Table 1 |
| u(2) 0.72 to 0.83, above r(2) in all pairs | confirmed | 8 engine-model pairs | Sec 2, Table 1 |
| Re-read cost 0.18 to 0.34 CUDA | confirmed | Metal 0.88 to 1.04, MLX 0.27 to 0.40 | Table 1 |
| eps 0.054 CUDA | confirmed | Metal 0.031, MLX-LM 0.148 | Sec 4 intro table |
| Best-k within one at 10 to 11 of 11 (CUDA) | confirmed | Measured-time version: all 11 | Sec 4.3, Table 3 |
| DSV2L within one at all 22 values | confirmed | CUDA, two depths x 11 | Sec 4.4, Table 4 |
| Nsight: 70 profiles, within 0.2 to 2.5% | confirmed | OLMoE and gpt-oss, one layer, n=2..8 | Sec 4.1, Fig 3 |
| "Under an hour per model" | confirmed | DSV2L: 22 min CUDA, 48 min Metal | Sec 4 intro |
| Eq. 5 step time; Eq. 6 saving; Eq. 7 u<r | confirmed | | Sec 3.1 |
| Eq. 8 to 9 speedup, G_a(k) | confirmed | | Sec 3.2 |
| Eq. 10: k* >= j iff a^j V(j-1) > G_a(j-1) c_j | wrong | Holds only if the step time is convex and non-decreasing (0 <= c1 <= c2 <= ...); note omits this | Sec 3.3 |
| k* = smallest maximizer, non-decreasing in a | confirmed | | Sec 1; Sec 3.3 |
| Eq. 11 to 16 reuse threshold | confirmed | | Sec 3.4 |
| "eps/(1-eps) is the best-k and speedup error" | wrong | delta <= eps/(1-eps) bounds the relative step-time error; speedup bound is (1+d)/(1-d) (Eq. 21), throughput loss 2d/(1+d) (Eq. 20). 10% eps gives 25% speedup bound is right | Sec 3.5, Table 2 (Eq. 17 to 21) |
| Lossless: CUDA identical greedy tokens, both models, 3 prompts | confirmed | Also verify argmax agrees 132/132 OLMoE, 128/132 gpt-oss (4 near ties) | App E Engine changes |
| Lossless: Metal Qwen3 diverges on 1 of 3 prompts at position 12 | confirmed | OLMoE and gpt-oss identical | App E |
| Speculative runs use an oracle draft only, so acceptance is modelled | wrong | Oracle draft is used for the main runs (seeded corruption), but App D.3 runs a real draft: Qwen3-30B-A3B drafted by Qwen3-0.6B on llama.cpp Metal, 38 held-out MT-Bench prompts; plain decoding fastest on 33 of 37; median speedup 0.877 at k=1, 0.517 at k=8 (per-slot kernel) | App D.2; App D.3 |
| "On 4070 Ti SUPER u(2) above r(2) for all four models" | wrong | True for all 8 engine-model pairs, but CUDA has 3 models (OLMoE, gpt-oss, DSV2L) | Table 1 |
| Our 4070 is Ada, 504 GB/s | could not check | Not a paper claim; the paper never mentions the 4070 | n/a |
| Arithmetic: 1.5 MiB/expert, 60 MiB over 40 layers | confirmed | 12/8=1.5; x40=60 | note Idea 1 |
| Arithmetic: 0.0328 ms per MiB at 32 GB/s; 4.6 ms for 2.3 GB at 504 GB/s | confirmed | 0.03277; 4.56 | note Idea 1 |
| Step times 20.3 / 28.2 / 34.1 ms (U=8, 12, 15) | confirmed | 480, 720, 900 MiB -> 15.7, 23.6, 29.5 ms, plus 4.6 | note Idea 1 |
| a=0.7: G=1.70, 2.19; speeds 0.0603 vs 0.0642; K=2 wins about 6% | confirmed | Exact ratio 1.065, so "about 6 to 7%" | note Idea 1 |
| a=0.5: G=1.50, 1.75; 0.0532 vs 0.0513; K=1 wins | confirmed | | note Idea 1 |
| Sec 3.3 proofs and Eq. 16 bodies | could not check | Proofs are in App B and Lean; not read. Eq. 16 statement itself matches the text | App B, C |

Note: the two "could not check" rows are the only ones outside the raw text read.
