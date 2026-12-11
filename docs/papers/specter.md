# Specter: Fast MoE Inference via Quantization-Enabled Multi-Step Speculative Offloading

> Note written by claude-haiku-5-5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2511.14102), read through WebFetch.
> Read caveat: WebFetch returns a small model's summary of the page, not the raw text. The first 100,000 of about 139,000 characters were summarized, and the rest only in part (appendix, references). Numbers below are as the summary gave them. Not checked against the page.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `specter-check.md` disagrees with this note, the check wins.

## Citation
arXiv:2511.14102, "Specter: Fast MoE Inference via Quantization-Enabled Multi-Step Speculative Offloading". Versions on the abstract page: v1 18 Nov 2025, v2 20 Oct 2026, v3 22 Oct 2026. I read the v3 HTML. The arXiv pages do not show the name "MoE-SpeQ" anywhere in the text I read, so the title in the task brief is not confirmed by the paper. Venue: not stated. Links: abstract https://arxiv.org/abs/2511.14102, full text https://arxiv.org/html/2511.14102. Code licence: not stated.

## The problem, in one paragraph
MoE models that exceed one GPU's memory offload experts to host memory, which creates a PCIe bottleneck on the critical path (Abstract, Sec. 1). Specter drafts with a 4-bit copy of the target itself, uses the draft's routing to predict which experts the target will need, and prefetches them while the draft runs. Verification is by the target, so output is the target's.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | NVIDIA A100 40 GB (Sec. 4.1.1) | RTX 4070, 12 GB |
| CPU, RAM | Xeon Silver 4310, 256 GB; PCIe 4.0 x16, 31.5 GB/s H2D (Sec. 4.1.1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Phi-3.5-MoE, Qwen1.5-MoE, DeepSeekV2-Lite (Table 2) | Qwen4-35B-A3B |
| Batch | 1 is the primary setting (Sec. 4.2.1); B = 1 to 32 in Sec. 4.2.2 | 1 |
| OS, engine | not stated | Windows, llama.cpp |

## How it works
1. Draft is GPTQ INT4 of the target. Expert MLPs are INT4 (group 128); attention, gate and shared experts stay FP16 and are shared with the target (Sec. 3.2.1).
2. Depth K is picked from a sweep over {2 ... 32}: K = 16, 8, 16 for DeepSeekV2-Lite, Qwen1.5-MoE, Phi-3.5-MoE (Sec. 3.2.2).
3. Draft router's top-k feeds per-layer activation counters (Eq. 2). At checkpoints, the top-M experts per layer are ranked, M = that layer's cache capacity (Sec. 3.3.1).
4. Prefetch in three phases: cold start, overlap with adaptive chunks sized so compute matches the transfer time, cleanup. Transfers use a separate CUDA I/O stream (Sec. 3.3.2).
5. Target's routing is authoritative. Cache hits go to compute, misses to the I/O queue; experts stay protected until their tokens finish (Sec. 3.3.3).
6. Target verifies K candidates in one causally masked pass; only accepted KV entries extend the cache (Sec. 3.2.3). Fused INT4 draft kernel and expert-grouped verify GEMMs (Sec. 3.4).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Average TPOT speedup | 1.50x, up to 1.88x | SpecMoEOff | A100 40 GB | Abstract, Sec. 4.2.1 |
| Phi-3.5-MoE TPOT | 163.3 ms | SpecMoEOff 292.1 ms; Transformers 960.6 ms | A100 | Sec. 4.2.1 |
| Qwen1.5-MoE TPOT | 35.3 ms | SpecMoEOff 66.4 ms | A100 | Sec. 4.2.1 |
| Ablation, DeepSeekV2-Lite | full 69.2 ms; removing PIO 83.5 (1.21x); removing PIO and SIC 94.4 (1.36x); removing all three 130.4 (1.88x) | | A100 | Table 5b |
| Cache hit rate | 99.85%, 98.62%, 96.25% at 16, 24, 32 GB | | DeepSeekV2-Lite | Fig. 17 |
| Latency hidden | 55.5% (DeepSeek), 60.5% (Qwen), 22.4% (Phi) | | A100 | Table 5a |
| Prefetch accuracy sensitivity | TPOT 63.0 to 84.2 ms as accuracy falls 1.000 to 0.410 | | | Table 6 |
| INT4 vs FP16 top-4 expert match | 90.8% mean | | Qwen1.5-MoE | Sec. 2.2, Table 1 |
| Draft acceptance | 96.63% | | | Sec. 3.2.2 |

## Lossless?
Claimed lossless. The paper says standard speculative sampling preserves the target's output distribution (Sec. 3.2.3) and claims "strict mathematical equivalence" for the expert reordering (Sec. 3.4.2). A quantized drafter only changes which tokens are proposed, not what is accepted, so under exact verification the output is the target's. Two caveats for us: the claim is about the distribution under sampling, and our bar is token identity at temperature 0, which must be checked directly. The 90.8% expert match means the drafter's routing differs from the target's on about 9% of top-4 picks; that changes speed, not output, under exact verification.

## What transfers to us, and what does not
- **Quantized drafter from the target (Sec. 3.2.1):** does not transfer as is. Our MTP layer is the model's own layer, in the format given; whether it can be quantized harder without losing acceptance is not stated.
- **Sharing non-expert weights with the target (Sec. 3.2.1, Table 4: 43% less memory on Qwen1.5-MoE at 12K context):** transfers in idea. Our MTP layer already shares the model file.
- **Activation counters to choose cache contents (Eq. 2, Sec. 3.3.1):** transfers as a method. It replaces guessing with the draft's own routing.
- **Protecting in-use experts from eviction (Sec. 3.3.3):** relevant to llama.cpp's LRU cache (`--moe-cache-mib`), which does not protect a whole verify pass by default as far as I know. Not stated in this paper for llama.cpp.
- **Depth K sweep (Sec. 3.2.2):** transfers as a method. Their best K (8 to 16) is far above our 2.

## Idea candidates
1. **Choose the cache's contents from the MTP layer's expert counts (L3 Placement, L4 Routing).** Mechanism: Eq. 2 counters, top-M per layer. Build effort: small, if the MTP layer's router output can be read. Expected effect: unknown. Our cache size in experts per layer is not given in the brief, so the arithmetic cannot be done; the cache must hold 8 experts per layer for one token and 23.3 for a 3-token verify (uniform-routing count, see the MoESD note), so the MTP's ranking matters most when the cache is near 8 to 23 per layer.
2. **Use prefetch accuracy as a tuning target (L4, L7).** Table 6 shows TPOT rises 1.34x when prediction accuracy falls from 1.000 to 0.410. Expected effect for us: unknown until E16 measures how often the MTP's predicted experts match the real routing.
3. **Protect experts for the whole verify pass in the cache (L3).** Mechanism: Sec. 3.3.3. Effect: unknown. In the uniform case a 3-token verify needs 23.3 experts per layer; a cache that evicts any of them mid-pass re-reads them over PCIe.

## Open questions
- Does our MTP layer's router output predict the target's experts as well as the 4-bit draft does (their 90.8% match)? Needs E16.
- Venue, code, and the name "MoE-SpeQ": not stated.
- The text I could read has no limitations section. Sec. 5.3 says aggressive quantization can degrade quality.
