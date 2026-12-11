# moesd.md fact-check (arXiv 2505.19645v4, 16 Feb 2026, raw HTML read)

Verdict: about 30 claims checked: 22 confirmed, 5 wrong or misattributed, 1 not in paper (a quote), 2 could not check or only partly checkable. The expected-distinct-experts formula, T_exp, T_thres, the time model, sigma, the headline speedups, and the whole idea-candidate table (N(t), MiB columns) are correct. Errors are small: one equation number, one section number for target efficiency, an invented quotation ("not modeled"), a slightly loose quote, and an unlabeled MT-bench range. The "Lossless?" verdict is right; the paper does not report token identity. Idea arithmetic keeps per-expert (1.5 MiB) and per-layer (12 MiB for 8 experts) correct; the only slip is mixing GB/s and GiB/s in the 43 ms figure.

| Claim | Status | Correction | Where |
|---|---|---|---|
| v4 per header | confirmed | "arXiv:2505.19645v4 [cs.LG] 16 Feb 2026", CC BY 4.0 | header |
| Venue not stated | confirmed | No venue in text (references only) | whole paper |
| Code licence / repository: not stated | confirmed | No code link (only a ktransformers reference) | whole paper |
| Up to 2.29x, Qwen2-57B-A14B | confirmed | "at medium batch sizes" | Abstract, Sec. 1 |
| Four platforms 2xGPU-A, 2xGPU-B, 4xGPU-A, 4xGPU-C, GPUs unnamed | confirmed | Table 1 is 2xGPU-A; Table 2 covers the others | Sec. 4 |
| Qwen2-57B-A14B with Qwen2-0.5B draft; Mixtral-8x7B with Eagle head | confirmed | Eagle speculation head; also Opt-30b / Opt-350m (dense) used elsewhere | Sec. 4 "Models and datasets" |
| vLLM | confirmed | "vllm [46]"; 10 runs, mean of last 5 | Sec. 4 |
| CPU/RAM not stated | confirmed | | whole paper |
| Batch "1 to 100, 19 values, Appendix C.3" | partly wrong | 19 batch sizes (x 6 K values x 2 gamma = 228 measurements) is in C.2; the list reaching 100 is in the C.3 table | App. C.2, C.3 |
| SD "lossless technique" (Sec. 1) | confirmed | Exact: "a lossless technique to accelerate LLM inference" | Sec. 1 |
| Rejection sampling, Sec. 3.1 | confirmed | | Sec. 3.1 |
| Tables use T=0 and T=1 | confirmed | | Tables 1, 2 |
| Eq. 2: T_SD = R x (gamma T_D(B,1) + T_T(B,gamma) + T_reject) | confirmed | | Sec. 3.1 |
| Eqs. 3-4 speedup = T_AR/T_SD | confirmed | Eq. 3 is the ratio, Eq. 4 the normalised form | Sec. 3.1 |
| Eq. 5: sigma = ((1 - alpha^(gamma+1))/(1 - alpha))/(gamma+1) | confirmed | Also S/R = sigma x (gamma+1) | Sec. 3.1 |
| Eq. 8: N(t) = E(1 - ((E-K)/E)^t) | confirmed | Eqs. 6-7 derive it (i.i.d. Bernoulli per expert, Pr = 1 - ((E-K)/E)^t) | Sec. 3.2 |
| "With K = rho E, N(t) = E(1-(1-rho)^t) (Eq. 9)" | wrong (numbering) | Eq. 9 is T_thres = ceil(log_(1-rho)(1-tau)); the rho form of N(t) appears only inline inside Eq. 9, with no separate number | Sec. 3.2 |
| Eq. 10: T_exp = rho t / (1 - (1-rho)^t) | confirmed | = tK/N | Sec. 3.2 |
| T_thres, tau = 0.95 | confirmed | "usually a large ratio such as 0.95" | Sec. 3.2 |
| Uniform, independent routing assumed | confirmed | "i.i.d."; "uniformly activated experts, reasonable for well-trained MoE" | Sec. 3.2 |
| Load imbalance is "not modeled" (quoted) | not in paper | Phrase absent. The paper only assumes uniform routing is reasonable due to auxiliary-loss training | Sec. 3.2 |
| Latency model: 10 fitted parameters, least squares, Alg. 1 | confirmed | bias, k1, k2, k3, draft_bias, draft_k, reject_bias, reject_k, lambda, s | Sec. 3.3, Alg. 1, App. C.2 |
| 228 GPU measurements | confirmed | Only 21 are used for Fig. 4 (stride 11) | App. C.2 |
| Target efficiency T_T(B,1)/T_T(B,gamma), "Sec. 3.3" | wrong (section) | Defined in Sec. 3.1, not 3.3 | Sec. 3.1 |
| 2.29x Qwen2 HumanEval T=0 gamma=4, 2xGPU-B | confirmed | | Table 2 |
| 2.18x Qwen2 HumanEval T=0 gamma=4, 2xGPU-A | confirmed | | Table 1 |
| 1.79x Mixtral HumanEval T=0 gamma=4, 2xGPU-A | confirmed | | Table 1 |
| MT-bench T=0 "1.15x to 1.43x" | partly wrong | Holds for gamma=4 only (1.19, 1.26, 1.43, 1.15, 1.25). Over all gamma the range is 1.15 to 1.46 (2xGPU-B gamma=2) | Tables 1-2 |
| "more pronounced for MoE when batch exceeds 16" (quoted) | confirmed (quote loose) | Actual: "SD speedups become more pronounced for MoE when the batch size exceeds 16", supported by Fig. 6 in App. A.2 | Sec. 4.1 |
| "No numbers" for the dense comparison | confirmed | Only a figure (A.2) | Sec. 4.1, App. A.2 |
| Tables report the peak over batch sizes | confirmed | "peak speedup (x)" | Tables 1-2 |
| Qwen2-0.5B draft is dense and not like MTP | confirmed | | Sec. 4 |
| "Their experts are all in GPU memory; paper does not model PCIe" | confirmed | No offloading in this paper | whole paper |

## Idea-candidate arithmetic (E=256, K=8, 1.5 MiB per expert, 40 layers)
- N(1..4) = 8.00, 15.75, 23.26, 30.53: correct (256 x (1 - 0.96875^t)).
- MiB per layer = N x 1.5 = 12.0, 23.6, 34.9, 45.8: correct. Per pass x 40 = 480, 945, 1,396, 1,832: correct. The 12 MiB is treated as 8 experts together (1.5 MiB each): no confusion.
- "t=3 saves 0.74 experts, about 3%": 24 - 23.26 = 0.74; 0.74/24 = 3.1%: correct.
- "1,396 MiB at 32 GB/s is about 43 ms": that equals 32 GiB/s; at decimal 32 GB/s it is 1,396 x 1.0486 MB = 1.46 GB, about 45.7 ms. Small unit inconsistency, not a confusion of expert vs layer.
- "2.3 GB at 504 GB/s about 4.6 ms": 2.3/504 = 4.56 ms: correct (hardware figure is not from this paper).
- "Eq. in MoESD" used by sp-moe.md: it is Eq. 8, with E=256, K=8, t=3: correct.
