# MoE-Lightning: High-Throughput MoE Inference on Memory-constrained GPUs

> Note written by claude-haiku-5-5 on 2026-12-11 from the full HTML (https://arxiv.org/html/2411.11217v1), read through a summarizing fetch, not verbatim. Section and equation numbers are as the fetch reported them.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `moe-lightning-check.md` disagrees with this note, the check wins.

## Citation
Shiyi Cao et al. (UC Berkeley), "MoE-Lightning: High-Throughput MoE Inference on Memory-constrained GPUs", ASPLOS 2025 (venue per DBLP). arXiv:2411.11217, submitted 18 Nov 2024. Links: abstract https://arxiv.org/abs/2411.11217, full text https://arxiv.org/html/2411.11217v1. Code licence and language: not checked.

## The problem, in one paragraph
MoE models whose weights do not fit in GPU memory are run by offloading weights to CPU RAM and streaming them to the GPU. The paper targets high-throughput batch inference on a single 16 GB T4 with CPU RAM as the second memory level. It proposes a performance model (HRM) that bounds per-layer time by the CPU and GPU compute and by the transfers between them, and a schedule (CGOPipe) that overlaps CPU attention, GPU MoE FFN and weight transfers.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | T4, 16 GB (Table 2, S1); L4 (S2) | RTX 4070, 12 GB |
| CPU, RAM | 24-core Xeon 2.30 GHz, 192 GB (Table 2) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral 8x7B, 8x22B, DBRX | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active |
| Batch | Large batches, throughput | 1 (one person chatting) |
| OS, engine | not stated for the runs | Windows, llama.cpp |

## How it works
1. **HRM (Section 3, Definition 3.1, Eq. 7, Eq. 11, Eq. 12).** Each level i has bandwidth B_peak^i, peak P_peak^i, and links B_peak^{j,i}. A computation's roof is P = min(P_peak^i, B^i x I^i, B^{j,i} x I^j). Per-layer decode time is T = max(comm_cpu_to_gpu, T_cpu, T_gpu) (Eq. 12). The optimizer picks a placement and batch that minimise T under memory limits (Section 4.2). Only GPU and CPU levels are modelled; disk is out of scope (footnote 6).
2. **CGOPipe (Section 4.1, Appendix A.1).** During decode, GPU runs post-attention and MoE FFN of micro-batch k while CPU computes softmax attention for a batch two steps ahead. The next layer's weights are split into pages, one per micro-batch, interleaved with intermediate transfers. A weight buffer of 2 x sizeof(W_L) goes through pinned memory.
3. Prefill runs entirely on GPU with KV cache offloaded (Appendix A.1), not optimised further.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Throughput, HELM Synthetic Reasoning | 26.349 tok/s | FlexGen 22.691, DeepSpeed 11.832 | 1x T4 | Table 4 |
| Throughput, HELM Summarization | 4.52 tok/s | FlexGen 3.868 | 1x T4 | Table 4 |
| MTBench ablation, gen 128 | 30.12 tok/s (3.17x) | FlexGen with its policy 9.5 | 1x T4 | Table 5 |
| Headline | up to 10.3x (no padding), 3.5x (padded) | best baseline | 1x T4 | Section 1 |
| Multi-GPU scaling | 2.77-3.38x from 2 to 4 T4 | 2 x T4 | 8x22B | Section 5.3 |

Batch size for the table numbers: not stated in the fetched text.

## Lossless?
Not stated. The paper reports throughput only. It makes no claim that outputs match a reference model and reports no quality evaluation. Moving attention to the CPU and splitting the FFN across levels changes where arithmetic runs, so bit-exactness is not guaranteed by the design. Under our rule this paper gives no evidence either way.

## What transfers to us, and what does not
- **HRM as a ceiling formula.** Transfers in form: a per-token time is max over the parallel resources. It is only a bound. The paper's model is written for large batches, where weights are reused across many tokens. For batch 1 a MoE token reads a small set of experts, so the reuse argument changes. Partly holds.
- **CGOPipe overlap of CPU and GPU work.** The paper overlaps CPU attention with GPU FFN. For Qwen4 only 10 of 40 layers are full attention, and the CPU share here is mostly experts, not attention. The overlap idea (CPU work and GPU work running at once, with transfers in between) is the transferable part. The specific schedule is not.
- **Paged weights.** Pages are sized by micro-batch count. At batch 1 there is one micro-batch, so the paging gain they measure is absent. Does not transfer as shown.
- **Our llama.cpp expert cache** (`--moe-cache-mib`) keeps hot experts on the GPU. The paper has no expert-level cache; it streams whole layers. Different granularity.

## Idea candidates
1. **Layer L6 (execution): overlap CPU expert compute with GPU work for the same token.** Mechanism: while the GPU runs attention and the shared expert for layer k, CPU computes routed experts of layer k that are not in the GPU cache. Build: a thread on the CPU that takes the expert list from the router (needs L4, which knows the picks only after the router runs). Expected effect: per token, bytes on the CPU side are about 480 MiB at most (40 layers x 12 MiB, from our numbers). At 57.6 GB/s on paper that is 0.503 GB / 57.6 GB/s = 8.7 ms; the GPU always-used part is 2.3 GB / 504 GB/s = 4.6 ms. If they overlap perfectly, token time is about max(4.6, 8.7 x cpu_fraction) ms. Real gain: unknown until E15b measures the CPU's achieved bandwidth.
2. **Layer L3 (placement): choose placement by their roof formula, once per PC.** Mechanism: the probe fills B and P per level and picks the placement minimising the max. Build: a small optimiser in the probe (W6). Expected effect: unknown; the paper gives no number for batch 1.

## Open questions
- The paper's HRM bandwidth and FLOPS values for the T4 are not in the fetched text. Need the full PDF (not downloaded per the rules) to check whether Table 1 holds them.
- Does the appendix give per-layer timings that could check the max() model at batch 1?
- Expert-level granularity (not layer-level) is absent; a second paper may cover it (MoE-Lens, arXiv:2504.09345, is a follow-up the search surfaced; not read).
