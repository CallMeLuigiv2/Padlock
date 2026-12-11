# T-MAC: CPU Renaissance via Table Lookup for Low-Bit LLM Deployment on Edge

> Note written by claude-haiku-5-5 on 2026-12-11 from the full HTML (https://arxiv.org/html/2407.00088v2), read through a summarizing fetch, not verbatim. Section, table and figure numbers are as the fetch reported them.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `t-mac-check.md` disagrees with this note, the check wins.

## Citation
Jianyu Wei et al. (USTC and Microsoft Research), "T-MAC: CPU Renaissance via Table Lookup for Low-Bit LLM Deployment on Edge", arXiv:2407.00088 (v1 25 Jun 2024, v2 25 Mar 2025). Venue: not checked. Links: abstract https://arxiv.org/abs/2407.00088, full text https://arxiv.org/html/2407.00088v2, code https://github.com/microsoft/T-MAC (licence and language not checked).

## The problem, in one paragraph
Low-bit weight LLMs are usually run by dequantising weights to float and multiplying, which is slow on CPUs. T-MAC replaces the multiply with table lookups: activations are grouped into vectors of size g, a table of 2^g precomputed sums is built for each group, and each g-bit slice of the weight indexes that table. The weights are split into one-bit planes (Eq. 1), so an n-bit weight costs n lookup passes.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | none (CPU paper) | RTX 4070, 12 GB |
| CPU, RAM | Apple M2 Ultra, Jetson AGX Orin, Surface Book 3 (i5-1035G7), Raspberry Pi 5 (Table 2) | Ryzen 9 5900X (AVX2), 32 GB DDR4-3600 |
| Model | Llama-2-7B (2/3/4-bit), BitNet-b1.58-3B | Qwen4-35B-A3B, routed experts |
| Batch | Batch 1 implied for decoding (Section 2.1, edge devices); kernel batch size not stated | 1 |
| OS, engine | not stated for the kernels; integrated into llama.cpp | Windows, llama.cpp |

## How it works
1. **Bit decomposition (Section 3, Eq. 1).** A x W = sum over i of 2^i x (A x W_i), where W_i is one-bit.
2. **LUT build (Section 3.1, Algorithm 1).** Activations split into groups of size g. A table of 2^g sums is built online for each group (example g = 4, table [1,16]).
3. **Lookup and accumulate (Section 3.1).** Each g-bit weight group indexes the table; partial sums are added.
4. **Mirror consolidation (Section 3.3).** Table size halves by symmetry. Described as lossless.
5. **Table quantisation (Section 3.3).** fp16 table entries are quantised to int8 with a scale, to allow SIMD. Described as an approximation (Section 5.6).
6. **Fast 8-bit aggregation (Section 4).** Optional. Adds error.
7. **AVX2 and NEON (Section 4, Table 1).** NEON uses vqtbl1q_u8; AVX2 uses _mm256_shuffle_epi8, with the table duplicated across the 256-bit register so one instruction handles 32 indices. g = 5 would need slower instructions (ARM TBL2 or AVX-512 PSHUF).
8. **Offline weight re-layout (Section 3.2).** Permutation and interleaving done offline.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Kernel speedup, max / average | 6.6x / 3.6x | llama.cpp CPU | multi-device | Section 1 |
| End-to-end, Llama-2-7B 2-bit | 2.8x | llama.cpp | not stated in intro | Section 1 |
| Single-thread GEMV, 1/2/3/4-bit | up to 11.2x, 5.8x, 4.7x, 3.1x | llama.cpp | not stated | Section 5.2 |
| Multi-thread GEMV, 2-bit | 4.0x, 4.0x, 5.31x, 2.5x | llama.cpp | Pi 5, Orin, Surface, M2 | Section 5.2 |
| E2E single-thread, Pi 5 | 2.8x, 6.7x, 5.8x | llama.cpp | Raspberry Pi 5 | Section 5.3 |
| Llama-2-7B-4bit, single thread, M2 Ultra | 5.65 to 7.34 tok/s (8.97 with FA) | llama.cpp | M2 Ultra | Table 4 |
| Energy reduction | 20.6%, 61.2%, 51.3% | llama.cpp | M2 Ultra, multi-thread | Section 5.4 |
| Kernel NMSE, 4096x4096x1 | 3.33e-03 (llama.cpp), 3.35e-03 (T-MAC), 8.09e-03 (+FA) | | | Table 3 |
| WikiText2 PPL | 5.96 (llama.cpp and T-MAC), 6.38 with FA | | | Table 4 |

AVX2 has no separate benchmark breakdown in the fetched text. Our Ryzen 9 5900X was not tested.

## Lossless?
Not fully. Mirror consolidation is described as lossless (Section 3.3). Table quantisation to int8 is an approximation (Section 5.6): NMSE moves slightly, and the default setting matches llama.cpp's PPL (5.96) in Table 4. Fast 8-bit aggregation costs accuracy: PPL 5.96 to 6.38 and WinoGrande 70.8 to 67.8 (Table 4, Section 4). Section 3.3 says "without accuracy loss" while Section 5.6 concedes approximation error; the paper does not reconcile these. Under our rule, a kernel that changes the table precision changes the tokens, so it fails the token-identical check unless it is verified on our prompts.

## What transfers to us, and what does not
- **AVX2 path.** Present in the design (Table 1, Section 4). Transfers to our Ryzen in principle. Not measured on Zen 3.
- **Quant formats.** The paper tests GPTQ, BitDistiller, OneBit and BitNet weights (Section 5.1), and compares to llama.cpp's Q4_0 GGUF (Section 5.6). Whether it reads GGUF blocks directly (Q2_K, Q4_K and so on) is not stated. Qwen4's expert quant format is not in our notes, so compatibility is unknown.
- **Where it helps.** Authors note GPU wins at higher bits and larger shapes (Section 5.7). Our experts that run on CPU are the candidate; the 4070 keeps the always-used weights.
- **Batch 1 decoding.** The GEMV speedups are the relevant ones. Multi-thread GEMV is "primarily constrained by memory bandwidth" (Section 5.2), so on our DDR4 the gain is capped by RAM bandwidth, like everything else.

## Idea candidates
1. **Layer L5 (kernels): a LUT kernel for the CPU share of routed experts at low bit.** Mechanism: replace the AVX2 dequantised dot product for CPU-side experts with table lookup. Build: a new kernel plus offline re-layout, and a token-identical check. Expected effect: the paper's single-thread GEMV gain is up to 11.2x at 1-bit and 3.1x at 4-bit on their devices (Section 5.2). Our per-token CPU bytes are at most 0.503 GB (40 x 12 MiB) and RAM is 57.6 GB/s on paper; if the CPU were compute-bound, a 2x kernel gain would halve the CPU term, but on bandwidth-bound GEMV the gain is capped at the RAM limit. Net effect for us: unknown until a benchmark on the 5900X. Lossless status fails the rule unless the table is exact.
2. **Mirror consolidation only.** Mechanism: the exact half of the method (Section 3.3). Expected effect: a table-size reduction, not a speedup number in the paper; unknown.

## Open questions
- Does T-MAC read llama.cpp's GGUF blocks directly for K-quants? Not stated in the fetched text; check the code.
- AVX2 benchmark on a Zen 3 part: none in the paper.
- Batch size of the kernel benchmarks: not stated.
