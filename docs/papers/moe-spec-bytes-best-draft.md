# Speculative decoding for MoE: expert bytes, kernel bandwidth and the best draft length

> Note written by Claude Haiku 5.5 on 2026-12-11 from arXiv HTML (https://arxiv.org/html/2610.34440), read through a summarizing fetch, NOT the raw paper text. Sections 4 to 6 and the equations were read only as the digest reports them. The PDF was not read.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `moe-spec-bytes-best-draft-check.md` disagrees with this note, the check wins.

## Citation
Yuzheng Lan (ReClan AI Studio), "Speculative Decoding for Mixture-of-Experts Models: Expert Bytes, Kernel Bandwidth and the Best Draft Length", arXiv:2610.34440v1 (2026). Links: abstract https://arxiv.org/abs/2610.34440 ; full text https://arxiv.org/html/2610.34440 ; code: not public. The text says the engines, benchmark and Lean formalization are "available from the author on request". Licence: not stated.

## The problem, in one paragraph
At batch 1, a verify step of a draft of length k reads the union of experts over the k+1 positions. Whether this is worth it depends on how many bytes that union really reads and how fast each kernel reads them. The paper turns this into a measurable rule: deduplicated reads help only if the union share is below the bandwidth ratio (Sec. 3.1, Eq. 7), and it gives a closed-form way to find the best draft length k* from bytes per token and bandwidth (Sec. 3.3, 4.3).

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | NVIDIA RTX 4070 Ti SUPER, 672 GB/s, 48 MiB L2 (Sec. 2, App. D); also Apple M4 Max 546 GB/s | RTX 4070, 12 GB |
| CPU, RAM | not stated for CUDA runs | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | OLMoE-1B-7B (N=64, m=8), Qwen3-30B-A3B (N=128, m=8), gpt-oss-20b (N=32, m=4), DeepSeek-V2-Lite (Sec. 2, 4.4) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active, 1 shared; MTP draft |
| Batch | 1 (Sec. 2) | 1 |
| OS, engine | llama.cpp on CUDA (release b11617 referenced); MLX-LM and llama.cpp on Metal | Windows, llama.cpp with CPU-offloaded experts |

## How it works
1. Routing traces on WikiText-103, consecutive-token reuse rho(n) (Sec. 2, Eq. 1).
2. Bytes: a deduplicating kernel reads the union, E_dedup(n) = sum over layers of w_l U_l(n); a per-slot kernel reads m*n*W (Sec. 1 "Bytes", Eq. 2 to 3).
3. Effective bandwidth: fit t_slot = t_op + c_u U b + c_re (n m - U) b on single-layer runs (Sec. 2, Eq. 4, Table 1, Fig. 2). The re-read cost separates cached repeats from memory reads.
4. Ratio test: r(n) = beta_dedup / beta_slot, u(n) = E_dedup / E_slot. Deduplication is faster exactly when u(n) < r(n) (Sec. 3.1, Eq. 7).
5. Step time: tau_p(n) = t0 + D(n)/beta_D + E_p(n)/beta_p(n) + phi_p(n); verify time V(k) = tau_p(k+1) + h(k) (Sec. 3.1, Eq. 5).
6. Saving: S(n) = (E_slot/beta_slot)(1 - u/r) (Sec. 3.1, Eq. 6).
7. Speedup: with a per-position acceptance a, G_a(k) = 1 + a + ... + a^k, and the speedup is G_a(k) V(0) / V(k) (Sec. 3.2, Eq. 8 to 9).
8. Best draft length: T_a(k) = G_a(k) / V(k); k* is the smallest maximizer. k* is non-decreasing in a (Sec. 1, 3.3). The step points a_j are exact; k* >= j iff a^j V(j-1) > G_a(j-1) c_j (Sec. 3.3, Eq. 10), with c_i = V(i) - V(i-1).
9. Reuse threshold for the deduplicating case (Sec. 3.4, Eq. 11 to 16).
10. Error bound: relative bandwidth error eps gives a best-k and speedup error of at most eps/(1-eps) (Sec. 3.5, Eq. 17 to 21). The paper says a 10% bandwidth error moves the speedup by at most about 25%.
11. Validation: predictions match whole-model runs; DRAM bytes match the union bytes within 0.2 to 2.5% over 70 Nsight profiles (Sec. 4.1, Fig. 3).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Reuse rho(9), layer mean | 0.762 OLMoE, 0.780 Qwen3, 0.856 gpt-oss | uniform routing | not stated | Sec. 2, Fig. 1 |
| Reuse rho(2) | 0.363 OLMoE, 0.480 Qwen3, 0.492 gpt-oss | uniform 0.125, 0.0625, 0.125 | not stated | Sec. 2 |
| Bandwidth ratio r(2) | 0.37 to 0.75 | | 4 models, CUDA and Metal | Table 1 |
| Union share u(2) | 0.72 to 0.83; above r(2) in all pairs | | | Table 1 |
| Re-read cost | 0.18 to 0.34 CUDA | | | Table 1 |
| Error bound eps | 0.054 CUDA | | | Sec. 4 |
| Best-k accuracy | within one at 10 to 11 of 11 acceptance values | | CUDA | Sec. 4.3 |
| DeepSeek-V2-Lite | within one at all 22 acceptance values | | CUDA | Sec. 4.4, Table 4 |

## Lossless?
Not stated as a claim. The paper changes how experts are read (dedup kernel vs per-slot kernel) and the draft length; both are scheduling changes. It says it checked "equal output with deduplication off and on": on CUDA "identical greedy tokens on both models and three prompts"; on Metal "Qwen3 diverges on one of three prompts at position 12" (App. E). So the dedup kernel is NOT guaranteed identical on every setting; the paper reports one divergence on Metal. The draft-length rule itself is about speed only. Its speculative runs use an oracle draft with a seeded corruption (App. D.2), so the acceptance numbers come from a modelled draft, not from a real drafter.

## What transfers to us, and what does not
- The step-time model (Eq. 5) and the rule "best k from V(k) and G_a(k)" (Eq. 8 to 10): transfers, and is the most useful part for us. It needs only per-step verify times V(k) and an acceptance estimate.
- Deduplication rule u < r (Eq. 7): transfers as a test. On a 4070 Ti SUPER, u(2) is above r(2) for all four models (Table 1), so deduplicated reads were SLOWER at two positions there. Our 4070 (also Ada, 504 GB/s) may behave the same, so test it before building a dedup kernel.
- Reuse numbers: they are for OLMoE, Qwen3 and gpt-oss, not Qwen4. Not transferable as numbers.
- Oracle draft: does not match our MTP. Our acceptance must be measured on the real MTP head.
- Expert routing in llama.cpp with CPU experts: the paper uses experts in GPU memory. Our misses cross PCIe, so the bandwidth terms change. Not covered by the paper.

## Idea candidates
1. **Choose the draft length per step from measured verify times (L7, inference loop).** Mechanism: measure V(1), V(2), V(3) (verify of 1, 2, 3 positions) on our engine and an acceptance estimate a per step; then k* is the smallest maximizer of G_a(k)/V(k). Build: a timing table per PC, written by the probe (W6), and a per-step choice in the loop. Expected effect with our numbers (all assumed except the spec bandwidths; nothing measured yet). Per expert, all 40 layers: 40 x 1.5 MiB = 60 MiB (1.5 MiB = 12 MiB per layer per token / 8 experts). Let U(n) = experts per layer the n verified positions touch. Worst case, every expert misses the cache and crosses PCIe at 32 GB/s spec, so 1 MiB costs about 0.0328 ms. Always-used 2.3 GB on the GPU at 504 GB/s costs about 4.6 ms per step. Stand-in for U (paper's union share u(2)=0.75, Table 1, other model, NOT our router): U(2) = 2 x 8 x 0.75 = 12. U(3) = 15 is an assumption. Step times: 1 position (K=0), 480 MiB, 15.7 + 4.6 = 20.3 ms. 2 positions (K=1), 720 MiB, 23.6 + 4.6 = 28.2 ms. 3 positions (K=2), 900 MiB, 29.5 + 4.6 = 34.1 ms. With acceptance a = 0.7: G(1) = 1.70, G(2) = 2.19. Speed = G/V: K=1 gives 1.70/28.2 = 0.0603 tok/ms; K=2 gives 2.19/34.1 = 0.0642 tok/ms, so K=2 wins by about 6%. With a = 0.5: G(1) = 1.50, G(2) = 1.75, speeds 0.0532 vs 0.0513, so K=1 wins. The choice flips on a and U(3), so it must be measured on our MTP head and router (E16). An expert cache reduces the miss share and changes all of these numbers.
2. **Measure the dedup kernel on our PC before building it (L5, kernels).** Mechanism: their test u < r. Build: time the per-slot read and the deduplicated read of one layer's experts at 2 and 3 positions. Expected effect: unknown; the paper's Table 1 suggests it may lose at 2 positions on Ada.
3. **Bandwidth fit to predict the best k without full runs (L1 to L7, measurement).** Mechanism: fit t_slot on single-layer runs (Eq. 4); predict k* and speedup (Sec. 4). Build: one probe step per PC. Expected effect: their claim is that the fit takes under an hour per model (Sec. 4); our cost is unknown. The error bound (Sec. 3.5) says a 10% bandwidth error moves speedup up to about 25%, so the probe must be measured, not spec.

## Open questions
- Our union sizes U(n) per layer for Qwen4 (E16, router trace). Not measured.
- Our acceptance a for the MTP head. Not measured.
- Whether llama.cpp's expert-cache misses on PCIe behave like the paper's memory-read model. Not stated by the paper.
- Their Sec. 3.3 proof and Eq. 10 and 16 bodies were not read raw.
