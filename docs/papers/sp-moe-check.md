# sp-moe.md fact-check (arXiv 2510.10302, latest = v3, raw HTML read)

Verdict: about 30 claims checked: 21 confirmed, 5 wrong, 2 not in paper, 2 could not check. Most results numbers are right. The significant errors: (a) the "batched I/O alone 1.80x/1.59x/1.96x" figures are the cumulative prefetch plus batched I/O speedups, not batched I/O alone (alone it is about 1.06x to 1.14x per Table 3), and the "text vs table disagree" open question is mis-aimed; (b) "code: not stated" is wrong, the abstract gives an anonymous.4open.science link; (c) "1.07x to 3.5x" is not in the paper; (d) the paper's title in v3 is "SpecMoE: Accelerating MoE Model Inference via Speculative Decoding and Pipelined Prefetching", and the method is called SpecMoE throughout, not SP-MoE. The "Lossless?" verdict ("not stated, greedy") is correct. The idea arithmetic is right and keeps per-expert and per-layer sizes separate.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Title "SP-MoE: ... Speculative Decoding and Prefetching" | wrong | v3 title: "SpecMoE: Accelerating MoE Model Inference via Speculative Decoding and Pipelined Prefetching"; the method is "SpecMoE". Note's own caveat guessed this | v3 header |
| v3 dated 3 Dec 2026 | confirmed | Header reads "v3 [cs.DC] 03 Dec 2026" | header |
| v1 11 Oct 2025, v2 6 Nov 2025 | could not check | HTML shows only v3 | n/a |
| Venue not stated | confirmed | | whole paper |
| Code licence not stated | confirmed | | n/a |
| Code availability (open question "code: not stated") | wrong | Code link given: https://anonymous.4open.science/r/SpecMoE-2812/ | Abstract |
| GPUs 3090 24 GB, 4090 24 GB, A100 40 GB | confirmed | | Table 1 |
| CPUs Xeon Gold 6348 / 6338N / 8358P, 512 GB to 1 TB | confirmed (minor) | 8358P is "Intel Xeon Platinum 8358P"; memory 512 GB, 1T, 1T; PCIe 4.0 x16 | Table 1 |
| PCIe 32 GB/s | confirmed | "PCIe 4.0, 32 GB/s"; expert sizes 336 / 150 / 16.5 MB | Sec. 2.2 (also 3.3) |
| Models: Mixtral 8x7B + Mistral 7B draft, Phi-3.5-MoE, DeepSeek-Lite | confirmed | Drafts are Phi-mini-MoE and DeepSeek-Lite-AWQ (the note names only Mistral 7B). Table 5 is draft acceptance, not the model list | Sec. 4, Table 5 |
| Batch 1 (Sec. 7.1.2) | confirmed | | Sec. 7.1.2 |
| LRU cache | confirmed | | Sec. 3.4, 7.1.4 |
| Predictor feeds draft layer-l attention output into target layer-l gate | confirmed | | Sec. 3.2, Fig. 6 |
| k=1 Mixtral, 2 Phi, 6 DeepSeek-Lite | confirmed | In Sec. 3.3 (not 3.2). Text: Mixtral k=1 because its experts are huge (336 MB) | Sec. 3.3 |
| Cutoff layer L covers layers 0..L, two constraints (GPU memory, time overlap) | confirmed | | Sec. 3.3 |
| Queue, CUDA event, prefetch worker on own stream, equal LRU eviction | confirmed | Algorithms 1 and 2 | Sec. 3.4 |
| Cached experts computed first | confirmed | Reordered computation, as in ProMoE/Klotski | Sec. 7.1.3 |
| Accepts longest prefix | confirmed | | Sec. 1 |
| Greedy decoding | confirmed | "SpecMoE currently adopts greedy decoding"; sampling is future work | Sec. 7.8 |
| Abstract "TPOT speedup 1.07x to 3.5x" | not in paper | Abstract says up to 2.04x, 3.10x, 1.20x over MO, MI, AM (SD-enabled). 1.07x appears only as a Table 2 cell | Abstract |
| Peaks 2.04x / 3.10x / 1.20x; averages 40.0 / 37.6 / 12.2% | confirmed | 2.04x Mixtral MMLU-Pro on A100; 3.10x Phi HumanEval on A100. Average reductions over the 18 configs in Table 2 | Sec. 4.1 |
| "Batched I/O alone 1.80x, 1.59x, 1.96x" | wrong | These are the full (prefetch + batched I/O) speedups over the baseline. Prefetch alone: text 1.68x, 1.39x, 1.96x. Batched I/O's own increment from Table 3: Mixtral 0.8383 -> 0.7804 s = 1.07x; Phi 0.3445 -> 0.3023 = 1.14x; DeepSeek 0.1710 -> 0.1610 = 1.06x. Baseline is SD with draft length 1 | Sec. 4.2, Table 3 |
| "Table 3 ~1.85x for DeepSeek disagrees with text 1.80x" | wrong | Table 3 DeepSeek prefetch-only = 0.3162/0.1710 = 1.85x, against text 1.96x for prefetch-only. Cumulative 0.3162/0.1610 = 1.96x matches the text. Mixtral cumulative 1.4094/0.7804 = 1.81x (text 1.80x). Real inconsistency: DeepSeek prefetch-only 1.96 (text) vs 1.85 (table), and the text's "1.96x" for both | Sec. 4.2, Table 3 |
| Hit rate DeepSeek 40.06% vs AdapMoE 21.85% | confirmed | Others: MO 17.67%, MI 16.73% | Table 4, Sec. 4.3 |
| Top-1 accuracy 88.94% DeepSeek-Lite | confirmed | Mixtral and Phi about 88% | Sec. 7.2 |
| Draft acceptance 97.42 / 98.15 / 97.01% HumanEval | confirmed | Order matches the three model pairs | Table 5, Sec. 7.2 |
| Predictor overhead 0.39% | confirmed | "on average" | Sec. 7.1.1 |
| Table 2 example 0.83 / 0.96 / 1.45 s (Env 1, Mixtral, HumanEval) | confirmed | SM 0.83, AM 0.96, MO 1.45 | Table 2 |
| MTP / single-layer draft limitation | confirmed | Paper maps draft layer l to target layer l; Sec. 7.1.6 says one draft-layer attention output can inform multiple later target layers | Sec. 3.2, 7.1.6 |

## Idea-candidate arithmetic
- 256 x (1 - (248/256)^3) = 23.26: confirmed (note says 23.3). Misses at r=0.9: 2.33 per layer.
- 12 MiB / 8 = 1.5 MiB: the note correctly treats 12 MiB as the 8 active experts together. 2.33 x 1.5 x 40 = 140 MiB: correct.
- 140 MiB over 32 GB/s: 4.3 ms only if 32 GB/s is read as 32 GiB/s; with decimal GB/s it is about 4.6 ms. The sibling note (specmoeoff) uses decimal and gets 31 ms from 960 MiB, so the two notes mix conventions (tiny difference).
- Whether "Eq. in MoESD" matches: see moesd-check.md.
