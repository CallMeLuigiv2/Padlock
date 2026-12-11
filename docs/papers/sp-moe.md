# SP-MoE: Speculative Decoding and Prefetching for Accelerating MoE-based Model Inference

> Note written by claude-haiku-5-5 on 2026-12-11 from the FULL TEXT (https://arxiv.org/html/2510.10302), read through WebFetch.
> Read caveat: WebFetch returns a small model's summary of the page, not the raw text. The summary called the paper "SpecMoE" in its title line, but its content (cutoff layer, batched I/O, prefetch worker) matches the SP-MoE abstract. Numbers below are as that summary gave them. Not checked against the page.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `sp-moe-check.md` disagrees with this note, the check wins.

## Citation
arXiv:2510.10302, "SP-MoE: Speculative Decoding and Prefetching for Accelerating MoE-based Model Inference". Versions on the abstract page: v1 11 Oct 2025, v2 6 Nov 2025, v3 3 Dec 2026. I read the HTML at the unversioned link, which I took to be the latest. Venue: not stated. Links: abstract https://arxiv.org/abs/2510.10302, full text https://arxiv.org/html/2510.10302. Code licence: not stated.

## The problem, in one paragraph
Combining MoE with speculative decoding inflates GPU memory, and multi-token verification worsens CPU-GPU bandwidth contention. Existing MoE offloading systems are SD-agnostic (Abstract, Sec. 1). SP-MoE adds speculative expert prefetching driven by the draft model, a cutoff layer that bounds how deep prefetch goes, and a pipelined runtime with asynchronous prefetch threads and batched I/O.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | RTX 3090 24 GB, RTX 4090 24 GB, A100 40 GB; PCIe 4.0 x16, 32 GB/s (Table 1, Sec. 2.2) | RTX 4070, 12 GB |
| CPU, RAM | Xeon Gold 6348 / 6338N / 8358P, 512 GB to 1 TB (Table 1) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral 8x7B (target, Mistral 7B draft), Phi-3.5-MoE, DeepSeek-Lite (Table 5) | Qwen4-35B-A3B, 256 experts, 8 active, MTP draft |
| Batch | 1 (Sec. 7.1.2) | 1 |
| OS, engine | not stated; expert cache LRU (Sec. 3.4, 7.1.4) | Windows, llama.cpp |

## How it works
1. Draft model generates N draft tokens (Sec. 1, Fig. 1).
2. Cross-model expert predictor: the attention output of each draft layer l is fed to the target's gate for layer l, and the top-k experts are taken as critical. k = 1 for Mixtral, 2 for Phi-3.5-MoE, 6 for DeepSeek-Lite (Sec. 3.2, Fig. 6, Sec. 3.3).
3. Cutoff layer L: prefetch covers layers 0 to L, under two constraints on GPU memory and on timing, found from offline profiling (Sec. 3.3).
4. Queueing: predicted experts already cached are skipped; the rest go to a load queue with a CUDA event (Algorithm 1).
5. Prefetch worker on its own CUDA stream waits on each event, then does batched I/O; equal numbers of LRU experts are evicted (Sec. 3.4, Algorithm 2).
6. Cached experts are computed first (Sec. 7.1.3).
7. Verification: the target processes all N draft tokens in parallel and accepts the longest prefix consistent with its own predictions (Sec. 1).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| TPOT speedup | 1.07x to 3.5x over state of the art (abstract) | several | several | Abstract |
| Peak speedup | 2.04x, 3.10x, 1.20x over MO, MI, AM; average TPOT cut 40.0%, 37.6%, 12.2% | Mixtral-Offloading+SD, MoE-Infinity+SD, AdapMoE+SD | Env 1 to 3 | Sec. 4.1 (as summarized) |
| Batched I/O alone | 1.80x, 1.59x, 1.96x | baseline | Mixtral, Phi-MoE, DeepSeek | Sec. 4.2 (text); Table 3 gives about 1.85x for DeepSeek, so the text and table disagree |
| Hit rate, DeepSeek | 40.06% (SpecMoE) vs 21.85% AdapMoE | | | Table 4 |
| Predictor top-1 accuracy | 88.94% (DeepSeek-Lite) | | | Sec. 7.2 |
| Draft acceptance | 97.42%, 98.15%, 97.01% | | HumanEval | Table 5 |
| Predictor overhead | 0.39% | | | Sec. 7.1.1 |

Table 2 gives TPOT per model and dataset, for example Mixtral on HumanEval in Env 1: 0.83 s (SpecMoE) vs 0.96 s (AdapMoE) vs 1.45 s (Mixtral-Offloading+SD).

## Lossless?
Not stated as lossless. The acceptance rule is "the longest prefix consistent with its own predictions" (Sec. 1). Sec. 7.8 says SpecMoE uses greedy decoding. Under greedy matching, the output is the target's own greedy output, but the paper does not make that claim, and the batched I/O and reordering would need our token-identical check. The predictor only chooses which experts to load; it does not change the math.

## What transfers to us, and what does not
- **Predictor from draft layer attention into the target's gate (Sec. 3.2):** relies on a separate draft with one layer per target layer. Our MTP draft is a single layer. Whether its hidden state predicts the target's routing for later layers is not stated, so this is the main open question.
- **Top-1 predicted expert (k=1 Mixtral, k=2 Phi, k=6 DeepSeek, Sec. 3.3):** our k would be 8 per layer, and the paper does not test k=8.
- **Cutoff layer (Sec. 3.3):** the idea transfers; the constants do not.
- **Batched I/O and prefetch thread (Sec. 3.4):** transfers as an engineering idea; the paper's gain is measured against baselines we do not run.
- **The author's own speedups (Table 2):** do not transfer. Their hardware and models differ from ours, and their draft is a separate model.

## Idea candidates
1. **Prefetch experts for the next verify pass from the MTP layer's routing (L4 Routing, L7 Loop).** Mechanism: a per-layer predictor from the MTP layer's output, as in Sec. 3.2. Build effort: a measurement first (how often the MTP-predicted set matches the real routing), then a prefetch thread. Expected effect: under uniform routing, a verify pass of t = 3 tokens touches 256 x (1 - (248/256)^3) = 23.3 distinct experts per layer (Eq. in MoESD, applied to our E=256, K=8). If a predictor names the union with recall r, misses per layer are 23.3 x (1 - r). At r = 0.9 that is 2.3 misses x 1.5 MiB (12 MiB / 8 experts, assuming equal expert size) x 40 layers = 140 MiB per pass, about 4.3 ms at the 32 GB/s spec. r is unknown.
2. **Batched expert copies in one call (L8/L6).** Mechanism: Sec. 3.4 batched I/O. Effect: the paper reports 1.6x to 2.0x for this step (Sec. 4.2), but on other hardware and batch sizes; our effect is unknown.

## Open questions
- Does the MTP layer's hidden state predict the target's routing for layers after it? Not addressed here; needs E16.
- Text says 1.80x for batched I/O, Table 3 gives about 1.85x for DeepSeek. The paper is internally inconsistent here.
- Verification details and code: not stated.
