# specmoeoff.md fact-check (arXiv 2508.21706v2, HTML read raw)

Verdict: about 27 claims checked: 21 confirmed, 4 wrong or misleading, 1 not in paper (as written), 1 could not check. The numbers in the results table, Table 3, hardware and model sizes are right. The errors are a section number (r_miss), the hardware attribution of the headline speedups, an unreconciled "2.5x" vs "2.1x", and a few small attributions. The "Lossless?" verdict ("not stated") is correct: the paper never says lossless, greedy or acceptance rule beyond "verify the correctness of the draft tokens" (Sec. 4.2) and an acceptance-rate function a(k) in Sec. 3.1. The idea-candidate arithmetic is fine.

| Claim | Status | Correction | Where |
|---|---|---|---|
| 0.76% GPU utilization, Mixtral on A30 | confirmed | The 0.76% is derived from the roofline model of Sec. 3.3 | Sec. 1 |
| A30 933 GB/s, 4090D 1008 GB/s | confirmed | Table 1 also lists CPU-GPU link 25 / 23 GB/s | Table 1 (Sec. 3.2) |
| Intel Gold 6426Y / 5418Y, DRAM 250 / 190 GB | confirmed | Cloud limits, "configure the CPU memory as 250 ... 190" | Sec. 6.1, Sec. 3.3 |
| Mixtral-8x7B FP16 about 87 GB | confirmed | Experts 84 GB, non-expert 3 GB | Sec. 6.1 |
| EAGLE draft, under 2 GB | confirmed | 1.6 GB / 1.63 GB params | Sec. 5.2, 6.1 |
| Global batch 824 / 515 "in the roofline" | confirmed | Roofline workload: APPS, output length 1024, FP16 KV | Sec. 3.3 |
| KV cache lives in CPU DRAM | confirmed | Target KV on CPU; draft KV split GPU/CPU | Sec. 4.2, 5.2 |
| MKL CPU attention | confirmed | | Sec. 5.1 |
| Own runtime | wrong (minor) | Built on SGLang, with MoE-Lightning designs, 20,000+ LoC | Sec. 6.1 |
| OS not stated | confirmed | No OS named | whole paper |
| Draft KV split GPU/CPU, dynamic ratio | confirmed | | Sec. 4.2, 5.2 |
| Layer i+1 experts transfer while layer i computes | confirmed | Sentence is in 4.2 only; 5.1 is about chunked attention, not transfer | Sec. 4.2 |
| Separate CUDA streams, events, pinned memory | confirmed | Streams for compute, expert load, activation load, activation offload; text says "pin memory" | Sec. 6.1 |
| Optimizer sets batch/micro-batch; k swept with profiled estimator and DAG simulator | confirmed | DAG simulator is in 5.3; 4.1 describes the optimizer's components | Sec. 4.1, 5.3 |
| Expert cache adopted from MoE-Lightning | confirmed | "FFN, expert cache" designs from MoE-Lightning; no new prediction scheme | Sec. 6.1 |
| r_miss appears in Sec. 3.1 | wrong | It is in Sec. 3.2 (Cost Analysis, "cache miss rate") | Sec. 3.2 |
| Up to 2.5x over MoE-Lightning | confirmed | Abstract "up to 2.5x"; conclusion says 2.5x decode throughput. Intro (end of Sec. 1) calls 2.5x an "average speedup", which contradicts Sec. 6.2's 2.1x average; the note does not flag this | Abstract, Sec. 1, Sec. 7 |
| 1.6x to 2.9x, avg 2.1x vs MoE-Lightning; hardware A30 | wrong (hardware) | Numbers right, but stated "across various workloads, hardware configurations": A30 and 4090D, both datasets, not A30 only | Sec. 6.2 |
| 11.3x to 27.5x, avg 17.7x vs DeepSpeed-ZeRO-Inference; hardware A30 | wrong (hardware) | Same: both A30 and 4090D. Metric is "throughput" | Sec. 6.2 |
| SD speedup 1.53x APPS, 1.45x CNN/DM vs w/o SD; A30 | confirmed (numbers) | Paper does not say these are A30 only; hardware attribution could not be checked | Sec. 6.2 "Varying dataset" |
| Dynamic draft length about 2%, A30, 512/128 | confirmed | Authors say "not significant (2%)" because output (128) is short | Sec. 6.3 |
| Estimator error 9.7% (5.05 s vs 4.56 s), target 4.39 s, HtoD 3.70 s, k=5 | confirmed | Fixed seq 512, output 128, 5 draft tokens. Note: components range 4.1% to 26.8% error; draft model 26.8% | Table 3, Sec. 6.4 |
| "Sec. 5.3 calls throughput estimation inaccurate" | confirmed | It says theoretical-model estimates are inaccurate, motivating a hybrid profiled approach | Sec. 5.3 |
| Venue not stated | confirmed | arXiv v2, cs.DC, 31 Oct 2025; no venue | header |
| Code availability not stated | confirmed | No URL in text | whole paper |
| Verification rule not stated | confirmed | Only "verify the correctness of the draft tokens" | Sec. 4.2, 5.1 |
| Draft length sweep range | not in paper (note silent) | Paper sweeps 1 to 10; 1 means no SD | Sec. 6.3 |
| Sec. 2.3 cites EAGLE | confirmed | | Sec. 2.3 |
| "Batch size ... 515 to 824" as the paper's own batch | confirmed with caveat | These are roofline batches; end-to-end batch sizes are chosen by the optimizer and not tabulated in text | Sec. 3.3 |

## Idea-candidate arithmetic
- 2 x 12 MiB x 40 = 960 MiB; 960 MiB is about 1.007e9 bytes; at 32 GB/s that is about 31 ms (the note says about 30 ms: fine). The 12 MiB is read as the 8 active experts together per layer (about 1.5 MiB each); 2 x 12 assumes 2 tokens with no shared experts, so it is a worst-case upper bound, not an expected value. The note does not say 12 MiB is "per layer, 8 experts together", which is the ambiguity to fix, but the arithmetic itself does not confuse the two.
- "9.7% off (Table 3)": correct for the iteration total only.
