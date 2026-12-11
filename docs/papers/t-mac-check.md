# Check: t-mac.md (arXiv 2407.00088)

Checked against the raw arXiv HTML (v2). Verdict: 34 claims checked; 28 confirmed, 3 wrong, 2 not in paper, 1 could not check. Lossless verdict: the note is right that T-MAC is not bit-exact. The paper's own Table 3 shows NMSE 3.33e-03 (llama.cpp) vs 3.35e-03 (T-MAC), so output differs slightly for the same Q4_0 weights, from table quantisation (fp16 to int8), which Sec 5.6 calls "an algorithmic approximation included in our method". Only mirror consolidation is called lossless. The paper never claims bit-identical output; it claims "negligible" error, and identical PPL and accuracy on three tasks. Idea arithmetic: correct; 12 MiB is used as the per-layer total (0.503 GB = 40 x 12 MiB), not per expert.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Authors, title, arXiv id | confirmed | | header |
| USTC and Microsoft Research affiliation; v1 25 Jun 2024, v2 25 Mar 2025 | could not check | HTML has no dates or affiliations in the text read | n/a |
| Code at github.com/microsoft/T-MAC | not in paper | No such link in the HTML text (only llama.cpp, bitblas, etc.) | n/a |
| Dequantise-then-multiply is slow; LUT replaces multiply | confirmed | | Sec 1, 2.3 |
| Eq. 1: A x W = sum 2^i (A x W_i) | confirmed | | Sec 2.4/3 intro, Eq. 1 |
| n-bit weight = n lookup passes | confirmed | | Sec 3.1 |
| Group size g, table of 2^g entries, g=4 example [1,16] | confirmed | | Sec 3.1, Alg. 1 |
| Mirror consolidation halves table, "lossless" | confirmed | "This table compression method is lossless" | Sec 3.3 |
| Table quantisation fp16 to int8 with scale | confirmed | | Sec 3.3 |
| Table quantisation is an approximation | confirmed | "an algorithmic approximation included in our method" | Sec 5.6 |
| Sec 3.3 says "without accuracy loss" while 5.6 concedes approximation | confirmed | Sec 3.3: combined methods "without accuracy loss"; table quantisation impact "negligible"/"imperceptible" | Sec 3.3 |
| Fast 8-bit aggregation optional, adds error | confirmed | "could result in nonnegligible accuracy loss"; up to 1.29x faster | Sec 4, 5.5 |
| NEON vqtbl1q_u8, AVX2 _mm256_shuffle_epi8 | confirmed | Fast aggregation: vrhaddq_u8 / _mm256_avg_epu8 | Table 1 |
| AVX2 table duplicated across 256-bit register, 32 indices per instruction | confirmed | | Sec 4 |
| g=5 needs ARM TBL2 / AVX-512 PSHUF | confirmed | | Sec 4 |
| Offline permutation and interleaving | confirmed | | Sec 3.2 |
| Kernel speedup up to 6.6x, average 3.6x | confirmed | vs llama.cpp CPU, on M2 Ultra, Orin, Surface Book 3, Pi 5 | Sec 1 |
| E2E 2.8x Llama-2-7B 2-bit | confirmed | Stated in Sec 1; but Sec 5.3 gives 2.8x as the first of three Pi 5 models (Llama-2-7B-4bit, then 2-bit 6.7x, BitNet 5.8x). The paper is inconsistent | Sec 1 vs 5.3 |
| Single-thread GEMV max 11.2x, 5.8x, 4.7x, 3.1x for 1/2/3/4 bit | confirmed | | Sec 5.2 |
| Multi-thread 2-bit GEMV 4.0x, 4.0x, 5.31x, 2.5x, assigned to Pi 5, Orin, Surface, M2 | wrong (assignment) | Text says "on all four devices respectively" without naming them; Table 2 lists M2-Ultra, Pi 5, Orin, Surface in that order. The note's mapping is unsupported | Sec 5.2 |
| E2E single-thread Pi 5: 2.8x, 6.7x, 5.8x | confirmed | Models are Llama-2-7B-4bit, Llama-2-7B-2bit, BitNet-3B in that order | Sec 5.3, Fig. 8 |
| Table 4: 5.65 and 7.34 tok/s (8.97 with FA), M2 Ultra single-thread | confirmed | Un-quantized 3.79; 1.3x and 1.6x | Table 4 |
| Energy reduction 20.6, 61.2, 51.3% | confirmed | Models: 4bit, 2bit, BitNet-3B; M2 Ultra multi-thread | Sec 5.4 |
| Table 3 NMSE 3.33e-03, 3.35e-03, 8.09e-03 | confirmed | 4096x4096x1; FA about 2.5x NMSE | Table 3 |
| PPL 5.96 for both, 6.38 with FA; WinoGrande 70.8 to 67.8 | confirmed | WikiText2; un-quantized 5.80. Text says accuracy "drops by 0.3%", which contradicts the table (3.0 points) | Table 4, Sec 5.6 |
| Hardware: M2 Ultra, Orin, Surface Book 3 (i5-1035G7), Pi 5 | confirmed | | Table 2 |
| Models Llama-2-7B 2/3/4-bit, BitNet-b1.58-3B | confirmed | Also 1-bit Llama (OneBit); formats GPTQ (4), BitDistiller (2,3), OneBit (1) | Sec 5.1 |
| "OS, engine: not stated for the kernels" | wrong | OSes stated: OSX, Linux, Windows; baseline llama.cpp b2794 (May 2024); kernels via TVM + LLVM | Sec 5.1, 4 |
| "Kernel batch size not stated" | wrong | GEMV is N=1 (shapes MxKx1, Table 3); mpGEMM uses sequence length 256 | Sec 5.2, Table 3 |
| Batch 1 implied (Sec 2.1) | confirmed | "commonly with a batch size of one" | Sec 2.1 |
| GPU wins at higher bits / larger shapes | confirmed | Orin; T-MAC beats GPU at W1A16, comparable at W2/W3 | Sec 5.7 |
| Multi-thread GEMV "primarily constrained by memory bandwidth" | confirmed | | Sec 5.2 |
| Compares to Q4_0 GGUF; GGUF K-quant reading not stated | confirmed | llama-2-7b.Q4_0.gguf used in Sec 5.6; K-quants not mentioned | Sec 5.6 |
| Venue: not checked | not in paper | HTML shows none | n/a |

## Idea-candidate arithmetic
- 40 x 12 MiB = 480 MiB = 0.503 GB; at 57.6 GB/s, 8.7 ms: correct. 12 MiB is the per-layer total, not per expert. 
- Gains 11.2x (1-bit) and 3.1x (4-bit) match Sec 5.2; note correctly says these are single-thread, device-specific.
