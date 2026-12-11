# Pre-gated MoE: An Algorithm-System Co-Design for Fast and Scalable Mixture-of-Expert Inference

> Note written by Claude Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2308.12066v3, author preprint of the ISCA-51 paper).
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `pre-gated-moe-check.md` disagrees with this note, the check wins.

## Citation
Ranggi Hwang, Jianyu Wei, Shijie Cao, Changho Hwang, Xiaohu Tang, Ting Cao, Mao Yang (KAIST, USTC, Microsoft Research). Venue: ISCA-51, 2024 (author preprint). Links: arxiv.org/abs/2308.12066 (v3 at arxiv.org/html/2308.12066v3); code https://github.com/ranggihwang/Pregated_MoE (archived on Zenodo, doi 10.5281/zenodo.10976343). Code licence not stated; the arXiv page's CC BY-NC-ND 4.0 covers the paper.

## The problem, in one paragraph
In a standard MoE block, the gate selects experts and then those experts run, so the expert copy from host memory to GPU waits on the gate. Pre-gated MoE moves the gate one block earlier, so block N's gate chooses block N+1's experts and their copy overlaps block N's compute. The change needs a retrained model, so the outputs change.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | One NVIDIA A100 80 GB (Section VI) | RTX 4070, 12 GB |
| CPU, RAM | AMD EPYC 7V12, 1.8 TB DDR4 (Section VI) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Switch-Base-8/64/128, Switch-Large-128, Switch-XXL (Section VI) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active |
| Batch | Single batch (Section VI) | 1 |
| OS, engine | NVIDIA FasterTransformer (Section VI) | Windows, llama.cpp |

## How it works
1. **Pre-gate (Section III/IV).** The gate in block N selects experts for block N+1. The first block has two gates; the last has none.
2. **Training.** Pretrained expert weights are reused; the pre-gates are trained during fine-tuning with 256 x 256-token batches for 2,048 steps at learning rate 1e-4 (Section V).
3. **Overlap (Figures 7-9).** Block N's pre-gate runs, then block N+1's activated experts migrate from CPU to GPU while block N's experts compute. Only activated experts move.
4. **Memory (Equation 1).** GPU holds the dense parameters plus the activated experts of two consecutive blocks. No fixed number of experts is kept on the GPU.
5. **Optional expert cache (Section VI-D, Figure 15).** Caches 1% to 20% of experts on the GPU with LIFO, LFU or LRU.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| MoE block latency | 1.7x faster on average (max 1.9x) | MoE-OnDemand | A100 80 GB | Figure 10, Section VI |
| MoE block latency | 42x faster on average (max 125x) | MoE-Prefetch | A100 80 GB | Figure 10 |
| Overhead | 19% latency, 81% of GPU-only throughput (Section VI); 23% (Introduction) | GPU-only oracle | A100 80 GB | Section VI, Section I |
| Throughput | 1.5x avg (max 1.6x) vs OnDemand; 27x avg vs Prefetch | | A100 80 GB | Figure 11 |
| Peak GPU memory | 23% of GPU-only (Introduction says 4.2x less) | GPU-only | A100 80 GB | Figure 12 |
| Activated experts | Switch-Base-64 with top-1 activates 1.56% | | | Figure 14 |
| Accuracy | comparable, small gains and losses | baseline | | Table II |

## Lossless?
**No.** The pre-gate is retrained, so the network's routing changes. The paper's accuracy table shows small differences in both directions (for example, Switch-Base-8 on CB Web QA ExactMatch 26.0 baseline vs 28.2 pre-gated, Table II). Under our rule this method is out.

The lossless part is the overlap itself. A copy that runs during the current block's compute is a schedule change, and it needs a gate that can be evaluated early. Without retraining, the only early gate is a guess (see the other notes).

## What transfers to us, and what does not
- **Retrained pre-gate: does not transfer.** Changes outputs.
- **Overlap of expert copy with compute (Figures 7-9): transfers as a schedule, with a guessed gate.** Our copy is on the same PCIe link as the rest, so the overlap value depends on E15 measuring the link.
- **Memory rule (Equation 1): our layout already has the dense parts on GPU.** The experts-of-two-blocks rule is a GPU budget we do not need: our experts live in llama.cpp's cache.
- **Their speedups: do not transfer.** Their baseline is MoE-OnDemand and MoE-Prefetch on FasterTransformer, on an A100 with 80 GB; their 42x and 125x are over a baseline that copies every expert on demand. llama.cpp's cache already avoids most of that.
- **Expert cache (VI-D): transfers, lossless.** A 1% to 20% GPU cache with LRU is the same policy family as ours; the paper's gain is shown on their model.
- **Switch-XXL on SSD (Figure 16): not ours yet.** It shows the SSD path is slower; our SSD path is not measured.

## Idea candidates
1. **Lossless early prefetch, not retrained (L4 routing, L6 execution).** The paper's overlap idea with a guessed gate; see adapmoe.md candidate 1 and promoe.md candidate 1 for the arithmetic. Lossless. Effect with our numbers: a full token reads 480 MiB of routed experts (40 x 12 MiB), about 21 ms at 24 GB/s, against 25 to 28 ms per token. Unknown until E15b and E17 give our miss rate.
2. **Do not build the retrained pre-gate.** It changes outputs; it is out under our rule. Recorded so the idea is not picked up again by accident.

## Open questions
- The overhead figure differs between the Introduction (23%) and Section VI (19%); the paper does not reconcile them.
- The Switch-Base absolute throughput number is not readable in the extraction (Figure 11).
- The paper's accuracy gains are small and mixed; no token-identical test is reported.
- Last 1,234 characters of the page were not read by the extraction.
- Code licence not stated.
