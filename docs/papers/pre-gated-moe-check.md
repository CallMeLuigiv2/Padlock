# pre-gated-moe.md fact-check (arXiv 2308.12066 v3, raw HTML, full text including the artifact appendix)

Verdict: 24 claims checked. 22 confirmed, 2 wrong, 0 not in paper, 0 could not check. The latency, throughput, memory and accuracy numbers match, as does the "not lossless" verdict. Errors: the hardware and engine are in Section V (Methodology), not VI, and the model list mixes models that are not in Table I. The note says the last 1,234 characters were not read; the raw text shows they hold only the artifact appendix (code links), which confirm the URL. Arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| ISCA-51 2024 author preprint; CC BY-NC-ND 4.0 | confirmed | | Front matter |
| Code github.com/ranggihwang/Pregated_MoE, Zenodo 10.5281/zenodo.10976343 | confirmed | in the artifact appendix | Appendix |
| One A100 80 GB; AMD EPYC 7V12 64-core, 1.8 TB DDR4; PCIe gen4 32 GB/s | **wrong (section)** | values right; the note cites Section VI, it is Section V Methodology | Sec V, System configuration |
| FasterTransformer engine | confirmed | Section V, not VI | Sec V |
| Models "Switch-Base-8/64/128, Switch-Large-128, Switch-XXL" all in the evaluation setup | **wrong** | Table I has Switch-Base 8/64/128 and Switch-Large 128. Switch-XXL appears only in the SSD experiment (Fig 16) and Switch-Base-256 only in the memory scalability figure (Fig 12) | Table I; VI-B; VI-D |
| Single batch | confirmed | batch size 1 | Sec VI-A |
| Pre-gate in block N picks experts for block N+1; first block has two gates, last has none | confirmed | | Sec IV-B, Fig 6 |
| Pre-gates trained during fine-tuning: 256 sequences x 256 tokens, 2,048 steps, LR 1e-4 | confirmed | note says "pre-gates are trained"; paper fine-tunes the model, starting from the pretrained weights; both pre-gated and baseline use the same recipe | Sec V Model training; IV-B |
| Memory rule: dense params + active experts of two consecutive blocks | confirmed | | Sec IV-C, Eq 1 |
| MoE block latency 1.7x avg (max 1.9x) vs MoE-OnDemand | confirmed | | Sec VI-A, Fig 10 |
| 42x avg (max 125x) vs MoE-Prefetch | confirmed | | Sec VI-A, Fig 10 |
| Overhead 19% latency vs GPU-only (Switch-Base) | confirmed | block latency | Sec VI-A |
| 23% overhead (Intro) | confirmed | intro says "end-to-end inference latency"; different metric from the 19% block figure | Sec I |
| 81% of GPU-only throughput | confirmed | | Sec VI-A, Fig 11 |
| Throughput 1.5x avg (max 1.6x) vs OnDemand; 27x avg (max 55x) vs Prefetch | confirmed | also 111 tokens/s avg Switch-Base; Switch-Large 42 tokens/s | Sec VI-A, Fig 11 |
| Peak GPU memory 23% of GPU-only; Intro says 4.2x less | confirmed | 1/4.2 = 23.8%; also 0.2% above MoE-OnDemand | Sec VI-B; Sec I |
| Switch-Base-64 top-1 activates 1.56% | confirmed | | Sec VI-D, Fig 14 |
| Accuracy small gains and losses; Base-8 CB Web QA ExactMatch 26.0 vs 28.2 | confirmed | | Table II |
| Optional expert cache 1% to 20%; LIFO, LFU, LRU; on Switch-Large 128 | confirmed | | Sec VI-D, Fig 15 |
| Not lossless: pre-gate retrained, routing changes | confirmed | paper states comparable accuracy, not equal outputs | Sec IV-B, VI-C |
| "Overlap is the lossless part, needs an early gate" | confirmed | note's own reading; paper does not discuss a guessed gate | n/a |
| Switch-XXL on SSD slower than DRAM | confirmed | | Sec VI-D, Fig 16 |
| Open question: 19% vs 23% not reconciled | confirmed as stated | they measure different things (block vs end-to-end), which the paper does not say outright | Sec I; VI-A |
| Idea 1 arithmetic: 480 MiB, about 21 ms at 24 GB/s vs 25 to 28 ms token | confirmed | | n/a |
