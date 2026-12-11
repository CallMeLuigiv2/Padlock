# MoE-Infinity: Efficient MoE Inference on Personal Machines with Sparsity-Aware Expert Cache

> Note written by Claude Haiku 5.5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2401.14361, v3).
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `moe-infinity-check.md` disagrees with this note, the check wins.

## Citation
Leyang Xue, Yao Fu, Zhan Lu, Chuanhao Sun, Luo Mai, Mahesh Marina (University of Edinburgh). Venue: not stated on the page (only "ICML" appears as a keyword). arXiv:2401.14361, v3 dated 12 Mar 2025. Links: abstract and full text at arxiv.org/abs/2401.14361 and arxiv.org/html/2401.14361; code at https://github.com/EfficientMoE/MoE-Infinity (licence not stated; the CC BY-SA 4.0 on the page covers the paper).

## The problem, in one paragraph
Offloading MoE experts to host memory makes each token wait for expert copies over PCIe. The usual caches (LRU, frequency counting) do not use the routing pattern. MoE-Infinity argues that on a personal machine, batch is small, and that reuse of experts is skewed inside one request even though it evens out across many requests (Section 4.2, Contribution 1). It keeps per-request activation counts and uses them to pick what stays on the GPU and what to prefetch.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | Single RTX A5000, 24 GB (Section 5) | RTX 4070, 12 GB |
| CPU, RAM | Host memory 32 GB to 1 TB by model (Section 5) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | DeepSeek-V2-Lite, Mixtral, Switch, NLLB, Arctic (Section 5) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active, 1 shared, MTP draft |
| Batch | Latency runs at batch 1 (Table 1, Section 1) | 1 (one person chatting) |
| OS, engine | Not stated (their own runtime) | Windows, llama.cpp (LRU expert cache `--moe-cache-mib`, CPU share of misses) |

## How it works
1. **Expert Activation Matrix (EAM).** Each layer-by-expert matrix counts tokens per expert. Iteration EAMs are summed into a request-level EAM (rEAM) (Section 4.3).
2. **History store (EAMC).** A fixed-size collection of past rEAMs. A new request's EAM is matched to stored ones by cosine distance. Replacement keeps recent and similar entries (Section 4.5, Appendix B.1).
3. **Prediction (PredictEAM).** Matched EAMs are summed, row-normalised and scaled by a layer-proximity factor (1 - (i-l)/L) (Section 4.5, Figure 5).
4. **Eviction (Algorithm 1, lines 8-17).** Each cached expert gets priority p = (p_eam[layer] + eps)(1 - layer/L) / n_token. The lowest priority is evicted. Earlier layers are favoured (Section 4.6).
5. **Prefetch.** The prediction runs after each layer's routing decision and prefetches the next layer's predicted experts (Sections 4.3, 4.6). The details are folded into FetchOnDemand and omitted "for brevity" (Section 4.7).
6. **Placement.** All experts sit in host memory. Attention and KV cache stay on the GPU and are never evicted (Section 2). Experts are 90-99% of parameters (Appendix B.2).
7. **Transfers.** One I/O thread per GPU with pinned memory and DMA. It is said to saturate PCIe 4.0 (Appendix B.2). Prefetch is said to overlap attention and expert compute (Section 2).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| TPOT avg, DeepSeek-V2-Lite | 155 ms | vLLM 485 ms, DeepSpeed 737 ms, Mixtral-Offloading 1250 ms, Ollama 2590 ms | RTX A5000, PCIe 4.0 | Table 1 |
| GPU idle time | 51 ms | vLLM 254 ms, Ollama 2073 ms | same | Table 1 |
| Latency gain | 3.1-16.7x (abstract, Section 1); 2.7-13.7x (Section 6) | | | Abstract, Sec. 1, Sec. 6 |
| Long context, 2^12 to 2^17 tokens | compute 50 to 160 ms; on-demand fetch adds 137 ms | | DeepSeek-V2-Lite | Section 5.1, Figure 8 |
| Expert search overhead | 21 us (1K EAMs), 226 us (10K EAMs), under 1% of latency | | CPU | Appendix B.1 |
| EAMC capacity | lowest latency near 120 entries | | 290-task mix | Section 5.2, Figure 9 |
| Workload shift recovery | about 50 requests (within dataset), about 30 (across) | | | Table 3, Section 5.2 |

## Lossless?
The method, as described, uses no quantization, no expert skipping and no retrained gate. Its changes are only where experts are resident and when they are copied, so by design the same expert weights are used. The paper does not state output equivalence and gives no token-identical test. Status: lossless by design, not verified by the paper.

## What transfers to us, and what does not
- **Activation-aware eviction (4.6): transfers.** It is a cache policy, so it is lossless. Our `--moe-cache-mib` cache is LRU. The paper's claim is about multi-request reuse; for one chat the reuse inside a request is what matters, and that is the part they say is skewed (4.2). Whether it helps at 256 experts per layer is not stated. Their evidence is for about 100-expert models (4.1).
- **Request-level EAMC prediction (4.5): partly.** It needs a history of requests. Our one-user chat has a history, but the paper's gain comes from workload shift and dataset mix (Table 3), and our workload is not measured.
- **Prefetch (4.3, 4.6): transfers, with the gap unstated.** A wrong prefetch only costs bandwidth, so it is lossless. The paper gives no timing or bandwidth number for it.
- **Dense parts on GPU (Section 2): already our layout.** Nothing new.
- **Long-context buffer sizing (5.1): not relevant to us yet.** Their buffer shrinks from 3 GB to 1 GB at long context; our KV and draft layer take the 12 GB, which E15 must measure.
- **Their speedups (Table 1): do not transfer.** Their baselines are vLLM, DeepSpeed, Ollama and Mixtral-Offloading on another GPU and another model. None is llama.cpp's cache.

## Idea candidates
1. **Activation-aware eviction in our expert cache (L4 routing, L3 placement).** Replace LRU eviction with the paper's priority, using per-request counts. Lossless. Build: a per-expert counter in the cache, the priority of Algorithm 1, and a fixed-size history. Effect with our numbers: an expert is about 12 MiB / 8 = 1.5 MiB (assumption: the 12 MiB is the 8 active experts of one layer). A full token reads 40 x 12 MiB = 480 MiB of routed experts. Each +10 points of cache hit rate removes 48 MiB per token, which is 2.0 ms at 24 GB/s or 1.5 ms at 32 GB/s. Our warm rate of 36 to 40 tok/s is a token every 25 to 28 ms, so the gain is about 5-8% per 10 points. Whether 10 points is reachable is unknown.
2. **Next-layer prefetch with a predicted gate (L4, L6).** Only a guess, so lossless. Effect: a full miss costs 480 MiB, about 21 ms at 24 GB/s (15.7 ms at 32 GB/s), against a token of 25 to 28 ms. Hiding the transfer needs the copy stream to run in parallel with the GPU work. The fraction hidden is unknown until E15b measures it.

## Open questions
- Inconsistent PCIe figures in the paper: 24 GB/s (Table 1 caption) and 32 GB/s (Section 5).
- Inconsistent speed-up ranges: 3.1-16.7x (abstract) versus 2.7-13.7x (Section 6).
- Figure 7 holds the baseline values for Mixtral, which the text does not reproduce.
- Prefetch timing and bandwidth are not quantified (4.7).
- Code licence not stated.
