# SpecMoEOff: Accelerating MoE Inference by Hiding Offloading Latency with Speculative Decoding

> Note written by claude-haiku-5-5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2508.21706), read through WebFetch.
> Read caveat: WebFetch returns a small model's summary of the page, not the raw text. Numbers below are as that summary gave them, with section/table numbers from it. Not checked against the page.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `specmoeoff-check.md` disagrees with this note, the check wins.

## Citation
arXiv:2508.21706 (2025). Venue: not stated in the text I read. Links: abstract https://arxiv.org/abs/2508.21706, full text https://arxiv.org/html/2508.21706. Code licence and language: not stated.

## The problem, in one paragraph
MoE models whose weights are offloaded to CPU memory stall the GPU, because expert weights must cross the CPU-GPU link. Sec. 1 reports 0.76% GPU utilization for batch-1 streaming on an A30. Speculative decoding (SD) can share one expert load across several verified tokens, but the authors say the verification step itself becomes a transfer bottleneck. SpecMoEOff overlaps expert loading with drafting and verification, and tunes the draft length.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | A30 (933 GB/s, Table 1, Sec. 6.1); also 4090D (1008 GB/s) | RTX 4070, 12 GB |
| CPU, RAM | Intel Gold 6426Y / 5418Y, DRAM capped at 250 / 190 GB (Sec. 6.1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral-8x7B FP16, about 87 GB (Sec. 6.1); draft EAGLE, under 2 GB | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active, MTP draft layer |
| Batch | Global batch 824 / 515 in the roofline (Sec. 3.3); the KV cache lives in CPU DRAM | 1 |
| OS, engine | not stated; own runtime, MKL CPU attention (Sec. 5.1) | Windows, llama.cpp |

## How it works
1. Draft model proposes k tokens. Its KV cache is split between GPU and CPU, and a dynamic ratio moves requests as sequence length grows (Sec. 4.2, 5.2).
2. Target verifies all k draft tokens in one forward pass, layer by layer. Expert weights for layer i+1 transfer while layer i computes (Sec. 4.2, 5.1).
3. Separate CUDA streams for GPU compute, expert loads and activation movement, joined by CUDA events; pinned memory (Sec. 6.1).
4. An analytic optimizer sets batch and micro-batch sizes; draft length k is swept with a profiling estimator and a DAG simulator (Sec. 4.1, 5.3).
5. Expert cache adopted from MoE-Lightning (Sec. 6.1). No new prediction scheme is described; the miss term r_miss appears in Sec. 3.1.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Decode throughput | up to 2.5x (abstract/conclusion) | MoE-Lightning | A30 | Abstract |
| Decode throughput | 1.6x to 2.9x, average 2.1x | MoE-Lightning | A30 | Sec. 6.2 |
| Decode throughput | 11.3x to 27.5x, average 17.7x | DeepSeek-ZeRO-Inference | A30 | Sec. 6.2 |
| Speedup from SD | 1.53x (APPS), 1.45x (CNN/DM) | SpecMoEOff without SD | A30 | Sec. 6.2 |
| Dynamic draft length | about 2% | fixed draft length | A30, input 512 / output 128 | Sec. 6.3 |
| Estimator error | 9.7% (5.05 s actual vs 4.56 s estimated), target model 4.39 s, HtoD 3.70 s | n/a | A30, k=5 | Table 3, Sec. 6.4 |

Batch size is far above ours, so these speedups are for a throughput regime, not batch 1.

## Lossless?
Not stated. The text says the target "verifies the correctness of the draft tokens" in one pass (Sec. 4.2) and does not give the acceptance rule. The method does not change the weights, so if verification is standard exact greedy matching the output would be the target's own tokens. The paper does not claim token identity, so for us this must be checked, not assumed.

## What transfers to us, and what does not
- **Separate small draft model (EAGLE, Sec. 2.3):** does not transfer. Ours is the model's own MTP layer, which needs no extra weights, and that is an advantage.
- **Expert streaming overlapped with drafting and verification (Sec. 4.2):** the idea transfers. Whether it helps at batch 1 is unknown; the paper's own batch is 515 to 824.
- **Batch and micro-batch optimizer (Sec. 4.1):** does not transfer. Batch 1 leaves nothing to tune there.
- **CPU attention with KV in host RAM (Sec. 4.2):** does not apply. Our KV cache is on GPU.
- **Draft length sweep (Sec. 6.3):** transfers as a method. The paper says the gain from dynamic draft length is only about 2% on its own setting.

## Idea candidates
1. **Overlap expert loads for the next draft token with the current verify pass (L6, Execution).** Mechanism: separate CUDA streams for the expert copy and the compute, as in Sec. 4.2. Build effort: moderate, inside llama.cpp's backend. Expected effect: unknown. The paper gives no per-step numbers for our case. The bound is set by the bytes: one 2-token verify with all misses reads about 2 x 12 MiB x 40 = 960 MiB over PCIe at the 32 GB/s spec, about 30 ms, which is the scale to beat. Measure with E15b before estimating more.
2. **Pick the draft length from a measured latency model (L7).** Mechanism: their optimizer (Sec. 5.3) sweeps k with a profiled estimator. Effect: unknown; their estimator is 9.7% off (Table 3), and Sec. 5.3 calls throughput estimation inaccurate.

## Open questions
- What is the expert-cache hit rate per draft depth for our model? Not in this paper.
- Verification rule (greedy or sampling) is not stated. Needed before any lossless claim.
- Venue and code availability: not stated.
