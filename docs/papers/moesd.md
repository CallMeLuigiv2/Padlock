# MoESD: Unveil Speculative Decoding's Potential for Accelerating Sparse MoE

> Note written by claude-haiku-5-5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2505.19645), read through WebFetch.
> Read caveat: WebFetch returns a small model's summary of the page, not the raw text. The last 2,791 characters of about 102,800 were not read. Numbers and equations below are as the summary gave them. Not checked against the page.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `moesd-check.md` disagrees with this note, the check wins.

## Citation
arXiv:2505.19645, "MoESD: Unveil Speculative Decoding's Potential for Accelerating Sparse MoE" (v4 per the paper's own header). Venue: not stated. Links: abstract https://arxiv.org/abs/2505.19645, full text https://arxiv.org/html/2505.19645. Code licence: not stated.

## The problem, in one paragraph
The common view is that speculative decoding (SD) does not help MoE models. The authors argue that at moderate batch sizes MoE benefits more from SD than dense models do (Abstract, Sec. 1), because verifying several tokens activates more experts and so the target stays memory-bound. They give a time model, a closed form for expected activated experts, and measured speedups up to 2.29x on Qwen2-57B-A14B (Abstract, Table 2).

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | Four anonymous platforms: 2xGPU-A, 2xGPU-B, 4xGPU-A, 4xGPU-C (Sec. 4); models not named | RTX 4070, 12 GB |
| CPU, RAM | not stated | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Qwen2-57B-A14B target with Qwen2-0.5B draft; Mixtral-8x7B with EAGLE head (Sec. 4) | Qwen4-35B-A3B, 256 experts, 8 active, MTP draft |
| Batch | "moderate": 1 to 100, 19 values measured (Appendix C.3) | 1 |
| OS, engine | not stated; vLLM (Sec. 4) | Windows, llama.cpp with CPU expert offload |

Their experts are all in GPU memory. Our experts are offloaded, so the memory-bound term is a PCIe transfer, not an HBM read. The paper does not model that.

## How it works
1. Each SD round: draft proposes gamma tokens, target verifies them, rejection sampling keeps the correct prefix (Sec. 3.1).
2. Time model: T_SD = R x (gamma T_D(B,1) + T_T(B,gamma) + T_reject) (Eq. 2). Speedup = T_AR / T_SD (Eqs. 3-4). sigma = ((1 - alpha^(gamma+1)) / (1 - alpha)) / (gamma+1) (Eq. 5).
3. Expected distinct experts for t tokens: N(t) = E (1 - ((E-K)/E)^t) (Eq. 8). With K = rho E, N(t) = E (1 - (1-rho)^t) (Eq. 9). Assumes uniform, independent routing (Sec. 3.2).
4. Expert load time T_exp(t; rho) = rho t / (1 - (1-rho)^t) (Eq. 10), and a token count for near-full activation T_thres = ceil(log_(1-rho)(1-tau)) (Eq. 9 in the text, tau = 0.95 example).
5. Latency model: roofline term plus activated-expert and expert-load terms, 10 fitted parameters, least squares (Sec. 3.3, Alg. 1, Appendix C.2). 228 GPU measurements (Appendix C.2).

Note: the paper's form is 1 - ((E-K)/E)^t, which equals 1 - q^t with q = 1 - rho. The brief's N(1 - q^n) is the same formula.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Peak speedup | 2.29x (Qwen2, HumanEval, T=0, gamma=4) | autoregressive | 2xGPU-B | Abstract, Table 2 |
| Peak speedup | 2.18x (Qwen2, HumanEval, T=0, gamma=4) | autoregressive | 2xGPU-A | Table 1 |
| Peak speedup | 1.79x (Mixtral, HumanEval, T=0, gamma=4) | autoregressive | 2xGPU-A | Table 1 |
| MT-bench, T=0 | 1.15x to 1.43x | autoregressive | several | Tables 1-2 |
| Dense comparison | "more pronounced for MoE when batch exceeds 16" | | | Sec. 4.1 (no numbers) |

All speedups are at moderate batch sizes, not batch 1. Table 1 and 2 report the peak over batch sizes.

## Lossless?
Yes, by the paper's account: SD is "a lossless technique" (Sec. 1), with rejection sampling (Sec. 3.1). Its tables use temperature 0 and temperature 1. Under exact verification the output is the target's. Our check is token identity at T=0, which the paper does not report.

## What transfers to us, and what does not
- **N(t) = E(1-(1-rho)^t) (Eq. 8-9):** the closed form transfers as arithmetic. Its uniform-routing assumption is the weak point; load imbalance is "not modeled" (Sec. 3.2). Our routing is not measured yet (E16).
- **Time model and sigma (Eqs. 2-5):** transfers. The constants do not; our expert cost is a PCIe transfer, not an HBM read.
- **Target efficiency T_T(B,1)/T_T(B,gamma) (Sec. 3.3):** transfers as a metric for E15b.
- **Separate draft model, Mixtral EAGLE head (Sec. 4):** only the EAGLE head is close to our MTP layer. The Qwen2-0.5B draft is not.
- **Batch range and speedups:** do not transfer. Our batch is 1, and the paper argues the benefit comes at batch 16 and above.

## Idea candidates
1. **Choose draft depth by the expert-bytes count (L7 Loop, L2 Model).** Mechanism: N(t) gives the experts a verify pass touches. Our numbers, E = 256, K = 8, rho = 1/32, uniform routing, and 12 MiB of routed experts per layer per token (so 1.5 MiB per expert, if experts are the same size):

   | tokens in verify (t) | distinct experts per layer | naive sum (t x 8) | MiB per layer | MiB per pass, 40 layers |
   |---|---|---|---|---|
   | 1 | 8.00 | 8 | 12.0 | 480 |
   | 2 | 15.75 | 16 | 23.6 | 945 |
   | 3 | 23.26 | 24 | 34.9 | 1,396 |
   | 4 | 30.53 | 32 | 45.8 | 1,832 |

   Read-off: under uniform routing, the union is almost the naive sum (for t = 3 it saves 0.74 experts per layer, about 3%). So batching the verify saves little on expert bytes under uniform routing. The saving depends on real routing overlap, which is unknown. At PCIe 4.0 x16 spec of 32 GB/s (a figure from the SP-MoE paper's setup, not from MoESD), the 1,396 MiB for t = 3 with all misses is about 43 ms per pass, against about 4.6 ms for the 2.3 GB of always-used weights at 504 GB/s. Expected effect of a draft-depth rule: unknown until the cache hit rate and real overlap are measured.
2. **Test whether real routing overlaps more than uniform (L4).** Mechanism: measure distinct experts per layer across real verify passes (E16) and compare to Eq. 8. Effect: this is the number the whole decision rests on. Unknown until measured.

## Open questions
- Real routing overlap across consecutive tokens in Qwen4 (E16). Uniform routing predicts almost no sharing at t = 3.
- The paper's "moderate batch" result (16 and up) does not show whether batch 1 with offload gains anything.
- Hardware of the four platforms and CPU RAM: not stated.
