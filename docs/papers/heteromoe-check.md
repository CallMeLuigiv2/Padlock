# Fact-check: heteromoe.md

Checked against the raw arXiv HTML text of 2611.40668v1 (30 Nov 2026), whole text read, including the appendix tail the writer missed. 28 claims checked: 23 confirmed, 5 wrong, 0 not in paper, 0 could not check. The platforms, models, equations, cost-model errors, ablations and the lossless numbers match. Errors: the speedups are end-to-end throughput, not "decode speedup"; the 68.7 vs 328 ms result is on the A6000 server (note says "not stated"); the 0.12% is decode only (prefill is 0.29%) and the note misreads what it means; and the Idea 1 per-miss costs have a unit slip.

| Claim (short) | Status | Correction | Where in paper |
|---|---|---|---|
| arXiv 2611.40668; links; licence not stated | confirmed | Authors Xu, Cui, Chen, Liu, Shi, He. No code link or licence in the text | Header |
| GPUs: H100 80 GB, RTX A6000 48 GB | confirmed | | Sec 6.1.1 |
| CPUs: EPYC 9654 96 cores 1,152 GB (H100); Threadripper PRO 5995WX 64 cores 512 GB (A6000) | confirmed | PCIe 5.0 x16 (H100), 4.0 x16 (A6000) | Sec 6.1.1 |
| Models DeepSeek-R1 (256, top-8), Kimi-K2 (384, top-8), Q4_K_M | confirmed | | Sec 2.1, 6.1.2 |
| Batch 30 to 600 | confirmed | 30, 80, 360, 600 from four datasets; Fig 15 sweeps 30 to 600 | Sec 6.1.3, 6.5.1 |
| GCC 11.4, CUDA 12.6, PyTorch 2.6; built on KTransformers | confirmed | | Sec 6.1.1, 5 |
| Sort uncached experts, choose m minimising max(t_cpu, t_gpu), prefix sums | confirmed | | Sec 4.2.3, Alg 1, Eq 5 |
| CPU cost: max of memory term and compute term plus fixed overhead | confirmed | | Sec 4.2.1, Eqs 1, 2 |
| GPU cost: last transfer completion and total kernel time | confirmed | | Sec 4.2.2, Eqs 3, 4 |
| Cache score s = 0.9 s_prev + c | confirmed | | Sec 4.4, Eq 6 |
| One GPU-to-host sync per layer; CPU task first; transfers overlap GPU; up to 8 experts prefetched | confirmed | The cap of 8 prefetched experts is in 4.4, not 4.3 or 5.1 | Sec 4.3, 4.4, 5.1 |
| Calibration 6 min (H100), 15 min (A6000) | confirmed | Least-squares fit takes about 2 s | Sec 6.7.2 |
| "Decode speedup" 1.88 to 2.78x vs KTransformers; 2.64 to 4.40x vs HybriMoE (H100); 1.73x/1.93x (A6000) | wrong | Numbers match, label does not: these are end-to-end throughput speedups (prefill + decode) at 32 and 64 generated tokens. Decode-only gains are smaller: 1.48 and 1.67x at 32 tokens (batch 30, 80); 2.87 and 3.80x vs HybriMoE (batch 360, 600). Abstract ranges: 1.45 to 4.40x, 1.51 to 3.70x (Kimi), 1.16 to 3.86x (A6000) | Sec 6.2.1, 6.2.2 |
| Fused CPU call: 68.7 ms vs 328 ms predicted, about 200 experts, hardware "not stated" | wrong | Numbers confirmed. Hardware is stated: the A6000 server, ShareGPT-V3 decode, batch 600 | Sec 3.4, Fig 7 |
| Hottest-first at most 0.12% better than best alternative (H100) | wrong | 0.12% is for decoding; prefill is 0.29%. Both are below the model's error | Sec 6.4 |
| "0.12% says order matters little, so we may skip the sort" | wrong | Same section: random, ID-ordered and coldest-first sets raise modeled decode time by 2 to 13% at batch 360/600. Only near-hottest alternatives are equal | Sec 6.4 |
| Cost-model error decode +2.6% CPU, -2.8% GPU, -1.8% call | confirmed | H100 decoding row | Table 2 |
| Parallelism ablation 1.53 to 1.68x (A6000), 1.56 to 1.66x (H100) | confirmed | Section is 6.6.1, not 6.5. 32-token generation | Sec 6.6.1, Fig 17 |
| Caching ablation A6000 12, 6, 3%; H100 21, 17, 13, 11% | confirmed | A6000 caches 17, 16, 11 experts per layer; H100 34 to 43 | Sec 6.6.2 |
| CPU kernel vs KTransformers 1.00x, 1.03x (batch 30, 80); 1.18x, 1.52x (360, 600) | confirmed | It is the AVX-512 VNNI CPU expert kernel; prefill 2.20 to 2.33x. A6000 keeps the old kernel (Zen 3, no AVX-512) | Sec 5.3 |
| Lossless: only summation order differs, relative L2 error below 3.5e-4 on the CPU branch | confirmed | | Sec 5.3 |
| Batched logits processing gives bitwise-identical scores | confirmed | Applies to the sampling warper, not the experts | Sec 5.4 |
| Quality: AIME2024 pass@1 57.3% both; MTBench pass@1 95.0% both | confirmed | HybriMoE 63.3% and 92.5%. Paper says nondeterminism makes runs vary by up to 5.3 points | Sec 6.8, Table 4 |
| "Paper does not test batch 1" | confirmed | Smallest batch is 30 | Sec 6 |
| Cache gains "3 to 21%" | confirmed | | Sec 6.6.2 |
| Arithmetic: 8 x 0.22 = 1.8 ms; 8 x 0.39 = 3.1 ms | wrong | Products are right (1.76, 3.14) but 0.22 and 0.39 ms are for the whole 12 MiB / 8-expert layer set (the note's own 1.5 MiB per expert). Per miss about 0.027 and 0.049 ms; the whole 8-miss case is 0.22 ms CPU or 0.39 ms copy | Idea 1 (not a paper claim) |
| Arithmetic: 12 MiB at 57.6 GB/s = 0.22 ms, at 32 GB/s = 0.39 ms | confirmed | | What transfers |
| H100/A6000 servers have PCIe 4.0 and 5.0 | confirmed | A6000 4.0, H100 5.0 | Sec 6.1.1 |

Extra facts: the paper's own per-transfer time is 1.11 ms (Fig 5) to 1.18 ms (Sec 6.4) per expert on the A6000; the scheduler decision takes 0.10 to 0.17 ms (Sec 6.7.1).
