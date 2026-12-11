# Efficient CPU-GPU Collaborative Inference for MoE on Memory-Limited Systems

> Note written by Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2512.16473), read through a summarizing fetch. The fetch returned a condensed account with section and table numbers, not the raw text. Numbers need a check against the HTML before use.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `cpu-gpu-collaborative-cache-check.md` disagrees with this note, the check wins.

## Citation
arXiv 2512.16473 (v1). Accepted to ASP-DAC 2026 (per the fetch summary). Links: abstract https://arxiv.org/abs/2512.16473, full text https://arxiv.org/html/2512.16473. Code licence and language: not stated in the summary.

## The problem, in one paragraph
With the MoE weights larger than GPU memory, a miss costs a PCIe transfer of an expert (Table I shows about 28 ms of GPU communication per Mixtral FFN layer, against 0.3 ms of GPU compute). The paper keeps a set-associative GPU expert cache. On a hit the GPU runs the expert. On a miss, the attention output goes to the CPU, which runs the expert, while the missed weights are copied to the GPU in the background for later tokens. This is the design closest to our llama.cpp setup (`--moe-cache-mib`, `--moe-cache-cpu-share`).

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 4090, 24 GB (Sec. IV-A) | RTX 4070, 12 GB |
| CPU, RAM | Threadripper 7960X, 24 cores; RAM not stated (Sec. IV-A) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral 8x7B (8 experts, top-2, 340 MB per expert); Phi-3.5-MoE (16 experts, top-2, 152 MB per expert) (Table II) | Qwen4-35B-A3B, 256 experts, top-8 |
| Batch | single request; no batch value given (Sec. IV-A) | 1 |
| OS, engine | not stated; built on mistral-inference (Sec. III) | Windows, llama.cpp |

## How it works
1. On each layer, check whether the required experts are in the GPU cache (Sec. III, Fig. 4).
2. Hit: run on GPU, no transfer. Miss: send the attention output to the CPU, which runs the expert FFN. Layers past cache coverage run all experts on CPU (Sec. III, Fig. 4).
3. Missed weights are copied to the GPU in the background (post-fetch) to fill the cache (Sec. III).
4. Cache layout: N indexes by M ways, set-associative. Slots S = floor(free GPU memory / expert size), N = floor(S / M). On a 24 GB card Mixtral gets about 56 slots; 4-way gives 14 indexes (Sec. III-B).
5. Eviction is LRU. LRU beats FIFO slightly; LRU beats random by 5 to 15% on Mixtral (Sec. IV-D, Fig. 6).
6. Two CUDA streams, so attention-output transfers do not wait behind weight transfers (Sec. III-C).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Peak tokens/s, Mixtral | up to 4.8 | prefetching baseline, 4.4x | RTX 4090, 24 cores | Sec. I, IV-B |
| Peak tokens/s, Phi-3.5-MoE | up to 10.4 | 4.3x | RTX 4090, 24 cores | Sec. I, IV-B |
| vs Fiddler | about 1.6x | Fiddler | RTX 4090 | Sec. IV-B |
| vs CPU only | 15 to 35% (Mixtral), 50 to 250% (Phi) | CPU only | RTX 4090 | Sec. IV-C |
| GPU compute vs comm per Mixtral layer | 0.25 ms vs 28.02 ms | n/a | RTX 4090 | Table III |
| CPU expert time, Mixtral, 1 / 8 / 24 threads | 44.12 / 15.76 / 7.34 ms | n/a | Threadripper 7960X | Table III |

## Lossless?
Not stated. The method runs the same weights, and the paper says nothing about output equality. A CPU expert kernel and a GPU kernel sum in different orders, so the token-identical check is required before any claim. The summary gives no evidence either way.

## What transfers to us, and what does not
- **Set-associative cache with LRU.** Our llama.cpp cache is an LRU too. The paper's set-associative layout gives no gain at our scale (they report only LRU versus FIFO versus random, Fig. 6). Holds as a description. Not a reason to change.
- **CPU runs the miss, GPU fills the cache in the background.** This is what `--moe-cache-cpu-share` already does. Holds for batch 1.
- **Table III's ratio.** GPU communication is about 112 times the GPU compute on their card for one Mixtral layer. On our card at spec 32 GB/s, one 12 MiB routed set per layer costs about 0.39 ms to copy. A 4070 compute for one expert is not measured here. The paper's numbers are for a 4090, not ours.
- **Their CPU time at 8 to 24 threads.** Our 5900X has 12 cores and 24 threads, but the paper's 44 to 7 ms is for Mixtral 8x7B's larger expert (340 MB). Our expert is about 1.5 MiB per expert (12 MiB over 8), so the figures do not transfer directly.
- **Two streams.** Holds on our side too: the attention output (small) and weights (large) go on separate copy engines. Whether llama.cpp does this is unchecked.

## Idea candidates
1. **Two CUDA streams for attention-output and weight copies (L6).** Mechanism: a copy stream for weights and one for the CPU-bound activations, so the small transfer does not wait. Build: small change inside the expert-offload path of our fork (W5). Expected effect: unknown. Their gain is not broken out in the summary.
2. **Background post-fetch to fill the cache on a miss (L3, L6).** Mechanism: a miss copies the expert to GPU after the CPU has computed it. Our `--moe-cache-cpu-share` may already do this; check the code first. Expected effect: unknown without the paper's breakdown.

## Open questions
- Is the post-fetch already in llama.cpp's cache code? Check before proposing it.
- The paper's Fig. 6 and Table III: the RAM speed is not stated.
- Set-associative layout at 256 experts: N and M for our cache would need the measured hit rate (E16).
