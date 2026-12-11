# Check: moe-lightning.md (arXiv 2411.11217)

Checked against the raw arXiv HTML (v1). Verdict: 26 claims checked; 21 confirmed, 2 wrong, 1 not in paper, 2 could not check (Qwen4 and follow-up facts outside the paper), plus 0 arithmetic errors. The "Lossless?" verdict (paper makes no output-equivalence or quality claim) is confirmed: there is no accuracy evaluation in the text. The idea-candidate arithmetic is internally correct and uses 12 MiB as the per-layer total for the 8 active experts, not per expert.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Authors/title, arXiv id, 18 Nov 2024 | confirmed | | header |
| "ASPLOS 2025" | not in paper | Venue is not stated in the HTML; the note already says "per DBLP" | n/a |
| Target: single 16 GB T4, CPU RAM as 2nd level | confirmed | | Sec 1, Table 2 (S1) |
| T4 16G, L4 (S2); 24-core Xeon 2.30 GHz, 192 GB | confirmed | S2 CPU is 2.20 GHz, 24-core, 192 GB (note only says L4) | Table 2 |
| Models Mixtral 8x7B, 8x22B, DBRX | confirmed | | Sec 5.1 |
| HRM defined in Sec 3, Definition 3.1 | confirmed | | Sec 3.2 |
| Eq. 7 roof = min(P_peak^i, B^i x I^i, B^{j,i} x I^j) | confirmed | | Eq. 7 |
| Eq. 11 = balance point | confirmed | | Sec 3.2, Eq. 11 |
| Eq. 12: T = max(comm_cpu_to_gpu, T_cpu, T_gpu) | confirmed | | Sec 4.2, Eq. 12 |
| Optimizer picks placement and batch under memory limits | confirmed | Search space: mu, N, A_g, F_g plus ratios; solved offline by MILP | Sec 4.2, App B.2 |
| Disk out of scope (footnote 6) | confirmed | "We do not consider disk offloading in this work" | Sec 4.1 footnote 6; App B "Disk" |
| CGOPipe: CPU attention runs ahead of GPU FFN | confirmed | Algorithm 1 comment: "Launch CPUAttn two batches ahead" | Sec 4.1, Alg. 1 |
| Weights chunked into pages, n = number of micro-batches | confirmed | | Sec 4.1 |
| Weight buffer 2 x sizeof(W_L), via pinned memory | confirmed | W_L is the part of a layer's weights stored in CPU memory | App A.1 |
| "Prefill runs entirely on GPU with KV offloaded (Appendix A.1)" | wrong | It is in the Sec 4 text (footnote 7: all prefill compute on GPU, KV cache to CPU, not optimised). A.1 covers the decode weight buffer and paging | Sec 4 intro |
| Synthetic Reasoning 26.349 tok/s; FlexGen 22.691; DeepSpeed 11.832 (S1) | confirmed | | Table 4 |
| Summarization 4.52 tok/s; FlexGen 3.868 (S1) | confirmed | DeepSpeed 0.965, FlexGen(c) 2.614 | Table 4 |
| MTBench gen 128: 30.12 (3.17x) vs FlexGen own policy 9.5 | confirmed | S1; FlexGen w/ our policy 16.816, +larger N 20.654 | Table 5 (Sec 6.1) |
| Headline up to 10.3x (no padding), 3.5x (padded) | confirmed | 10.3x is vs the best baseline on MTBench/HELM (Sec 5.2); 3.5x vs FlexGen, single GPU. Also in Sec 1 and Sec 8 | Sec 1, 5.2, 8 |
| Multi-GPU 2.77-3.38x from 2 to 4 T4, 8x22B | confirmed | The paper calls it super-linear | Sec 5.3 |
| "Batch size for table numbers: not stated" | wrong | Stated: S1 Synthetic Reasoning mu=36, N/mu=26 (N about 936); Summarization mu=4, N/mu=19; Table 5 MTBench MoE-Lightning(p) mu=36, N=504; FlexGen own policy mu=8, N=1112 | Tables 4, 5 |
| Open question: T4 HRM bandwidth/FLOPS in Table 1? | confirmed (answer) | No. Table 1 is a notation table. Only the L4 hardware config is given, as an image (Fig. 3) | Table 1, Fig. 3 |
| Lossless: no quality claim, no accuracy eval | confirmed | | whole paper |
| Cache: "paper has no expert-level cache; streams whole layers" | confirmed | Weights are paged per layer; experts are 2 pages each in the kernel | App A.1, Fig. 11 |
| MoE-Lens arXiv:2504.09345 follow-up | could not check | Not in this paper | n/a |
| Qwen4 facts (10 of 40 layers full attention, 256 experts, 12 MiB per layer) | could not check | Not from this paper | n/a |

## Idea-candidate arithmetic
- 40 layers x 12 MiB = 480 MiB = 0.503 GB: correct. 12 MiB is treated as the 8 active experts together per layer (so about 1.5 MiB each); the note does not mistake it for one expert.
- 0.503 GB / 57.6 GB/s = 8.7 ms: correct. 57.6 GB/s is dual-channel DDR4-3600 theoretical, not from the paper.
- 2.3 GB / 504 GB/s = 4.6 ms: correct (4.56).
- Caveat: "max(4.6, 8.7 x cpu_fraction)" ignores that the paper's Eq. 12 also has a CPU-to-GPU transfer term. Not an arithmetic error.
