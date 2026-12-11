# MoE-Spec: expert budgeting for speculative decoding

> Note written by Claude Haiku 5.5 on 2026-12-11 from arXiv HTML (https://arxiv.org/html/2602.16052), read through a summarizing fetch, NOT the raw paper text. Numbers and quotes are as that fetch reported them. The PDF was not read. Parts of the paper (the Eq. 5 to 8 bodies, Table 1 values) need a raw-text check.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `moe-spec-check.md` disagrees with this note, the check wins.

## Citation
McDanel et al., "MoE-Spec: expert budgeting for speculative decoding", arXiv:2602.16052 (2026). Links: abstract https://arxiv.org/abs/2602.16052 ; full text https://arxiv.org/html/2602.16052 ; code: not linked in the text read. The paper names EAGLE-3 (https://github.com/SafeAILab/EAGLE) as the base codebase. Licence of the MoE-Spec code: not stated.

## The problem, in one paragraph
In MoE speculative decoding, verifying a draft tree of M tokens makes the target load the UNION of every token's top-k experts (Sec. 3.1). With a 63-token tree that union covers most experts, so verification is memory-bound on expert weights and the extra draft tokens stop paying for themselves. The paper caps the number of experts loaded per layer at a budget B, chosen from a shortlist scored by routing probability summed over the draft tree (Sec. 3.2, router-based ranking, the default).

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | NVIDIA A100 80 GB (Table 2); 1 GPU for OLMoE and Qwen3, 2 for Mixtral (Table 3) | RTX 4070, 12 GB |
| CPU, RAM | not stated | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | OLMoE-1B-7B (64 experts, k=8), Qwen3-30B-A3B (128, k=8), Mixtral-8x7B (8, k=2) (Sec. 4.1) | Qwen4-35B-A3B: 40 layers, 256 experts, 8 active, 1 shared, MTP draft |
| Batch | 1 request, FP16, PyTorch 2.1 / CUDA 12.1 (App. A) | 1 (one person chatting) |
| OS, engine | PyTorch, EAGLE-3 drafter (Sec. 4.1) | Windows, llama.cpp (LRU expert cache, CPU share of misses) |

## How it works
1. Verification overhead (Sec. 3.1): a tree of M tokens needs the union of their top-k experts per layer.
2. Ranking (Sec. 3.2): static (calibration counts, Eq. 4), router-based (sum of routing probabilities over the tree, Eq. 5, the default), oracle (greedy reconstruction error, Eq. 6, an upper bound only).
3. Coverage (Sec. 3.3): a token whose experts fall outside the shortlist is handled by truncation (Eq. 7: missing experts contribute zero) or substitution (Eq. 8: top-k re-picked inside the shortlist, the default). Sec. 3.3 says every token gets k experts under substitution.
4. Algorithm 1 (App. B): router probabilities, aggregate per expert, keep top B, apply the coverage policy.
5. Draft size: 63 tokens, following EAGLE-3 (Sec. 4.1, App. A). Sweep 3 to 511 (Fig. 4, Table 2).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Throughput | 10 to 30% above EAGLE-3 at comparable quality | EAGLE-3 | A100 | Abstract, Intro |
| Speedup, Mixtral MBPP T=0 | 2.3x | EAGLE 1.7x | A100 | Sec. 4.2, Table 1 |
| Avg relative gain over EAGLE | Mixtral 27%, Qwen3-30B 16%, OLMoE 6% | EAGLE | A100 | Sec. 4.2 |
| Acceptance length change | 1.4% average reduction | EAGLE | A100 | Sec. 4.2 |
| Experts loaded, tree 255 | EAGLE-3 54 for 1.85x; MoE-Spec 32 for 2.1x | | A100 | Sec. 4.3, Fig. 4 |
| Selection overhead | 2 to 3% of generation time | | A100 | Sec. 4.3 |
| Quality at max speedup | Qwen3 about 95%, Mixtral about 78% | | A100 | Fig. 3 |

## Lossless?
NO. Per layer the method loads at most B experts. Under truncation, excluded experts contribute zero. Under substitution (the default), a token's experts are re-picked inside the shortlist, so the MoE output of verification changes. The paper measures quality loss (Fig. 3, Sec. 4.5, reconstruction error) and acceptance length (Sec. 4.2), not identity with the unbudgeted output. "Not stated" whether the verified tokens match the unbudgeted run.

Under our rule (same tokens as the reference engine) this method is OUT as a speedup. It could only be an arm reported as a different model, if the owner ever wants that.

## What transfers to us, and what does not
- Budgeting experts at verification: does not transfer under our goal, because it changes the math (see above).
- Routing-probability summing over the draft tree (Eq. 5): the idea of measuring how many experts a multi-token verify really touches is useful for our measurement (L4, E16), even if we never cut the set.
- Tree size 63 and the 1.4% acceptance number: EAGLE-3 is a separate draft model; our MTP is the model's own layer, and we draft 2 tokens, not a 63-token tree. Not transferable as numbers.
- Their 2 to 3% selection overhead: not stated for our engine.

## Idea candidates
1. **Measure the union per verify step on our model (L4, E16).** Layer: L4 routing. Mechanism: log the experts touched by the 3 positions of a 2-draft verify, per layer, to get the real union size U(3) instead of assuming it. Build: a counter in llama.cpp's expert path plus a trace file; no change to output. Expected effect: unknown until measured. Upper bound with uniform routing (not our router, a bound only): U(n) = 256 x (1 - (1 - 8/256)^n) gives U(2) = 15.75 and U(3) = 23.3 experts per layer, against 8 for a single token. Real routing reuses experts, so the true U is lower; the Lan paper (arXiv:2610.34440, Table 1) reports the union share at n=2 as 0.72 to 0.83 for other MoEs, which would put U(2) near 11.5 to 13.3 experts. Not our model.
2. **Do NOT ship budgeted verification as a speedup.** Layer: L5/L7. It fails our lossless rule. Expected effect in our numbers: not applicable. Record it as a rejected idea with this reason.
3. **Use the paper's "expert importance" measurement as a placement input (L3).** Layer: L3 placement. Mechanism: pick which experts stay in VRAM by how often the draft tree touches them, not by single-token counts. Build: a counter plus the cache policy. Expected effect: unknown; needs E16.

## Open questions
- The MoE-Spec code is not linked in the text read; its licence is not stated.
- The Eq. 5 to 8 bodies and Table 1 per-benchmark numbers were not read raw.
- Whether the paper's 1.4% acceptance loss holds for a self-MTP drafter is not stated.
