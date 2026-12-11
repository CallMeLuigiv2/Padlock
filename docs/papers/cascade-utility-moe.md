# Cascade: utility-driven speculative decoding for MoE

> Note written by Claude Haiku 5.5 on 2026-12-11 from arXiv HTML (https://arxiv.org/html/2506.20675), read through a summarizing fetch, NOT the raw paper text. The PDF was not read. Numbers are as that fetch reported them.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `cascade-utility-moe-check.md` disagrees with this note, the check wins.

## Citation
Authors and venue: not confirmed in the text read (arXiv:2506.20675v1, 2025). Links: abstract https://arxiv.org/abs/2506.20675 ; full text https://arxiv.org/html/2506.20675 ; code: none linked. Licence: not stated. The text says the modified engines and traces are "available from the author on request" (that is the other paper's wording; this paper's code availability was not found in the digest).

## The problem, in one paragraph
Speculation is usually always-on for dense models, but for MoEs it can slow decoding by up to 1.5x (Intro, Fig. 1(c)). The cost of verifying K draft tokens depends on the task: 3x for math, 2.3x for code, 2.6x for extraction at K=7 (Sec. 2.2, Fig. 4). No static K wins everywhere (Sec. 2.5). Cascade measures "utility" at runtime and picks K per workload.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | NVIDIA RTX 6000 Ada, 48 GB (Sec. 3) | RTX 4070, 12 GB |
| CPU, RAM | 24-core i9-14900K, 64 GB (Sec. 3) | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Mixtral, Phi-3.5, OLMoE, DeepSeek V1, Qwen-1.5 (Table 1); drafts are other models and EAGLE (Sec. 7.3) | Qwen4-35B-A3B with its own MTP layer, K=2 |
| Batch | not stated in digest | 1 |
| OS, engine | vLLM v0.6.6 (Sec. 6, Fig. 14) | Windows, llama.cpp |

## How it works
1. Utility (Def. 4.1): ratio of ETR improvement to speculation cost. Thm. 4.2: TPOT_spec = TPOT_base / U_spec. Fit R^2 = 99.4% over 120 points (Fig. 8).
2. Test-and-set (Sec. 5.3, Fig. 10): test up to M=4 K values for t=4 iterations each, then a set phase of S=16 iterations at the chosen K.
3. Start K (Sec. 5.3): the non-zero K with the highest recent utility.
4. Off switch (Sec. 5.4): if utility at K=1 is below 1, set K=0 for the set phase and retest every t+S iterations.
5. Back-off (Sec. 5.5, Fig. 11): double S each time K drops to 0.
6. Hill-climbing (Sec. 5.6, Fig. 12): move K in the direction utility rose; stop early on repeated drops, K=0, or convergence within 10%.
7. Overhead: the drafter still runs when speculation is off, about 2 to 3% (Sec. 6).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Worst-case slowdown | 5% | static K (up to 1.5x) | RTX 6000 Ada | Intro, Sec. 1 |
| Throughput gain | 7 to 14% over static K | static K | RTX 6000 Ada | Sec. 1, Sec. 9 |
| Back-off effect | worst case 14% to 5% | no back-off | RTX 6000 Ada | Sec. 5.5 |
| Mixtral vs best static K=2 | +18% | static K=2 | RTX 6000 Ada | Sec. 7 |
| Code, Cascade vs static K=3 | 57% vs 39% | static K=3 | RTX 6000 Ada | Sec. 7 |
| Config t=4, S=16 | 20% avg; t=2 gives 13%; S=32 gives 4% | | RTX 6000 Ada | Sec. 7.5 |

## Lossless?
NOT STATED. The paper does not say its outputs match non-speculative decoding. Cascade only changes K, the number of draft tokens per step, and the rejection sampler accepts tokens causally (Sec. 5.4). In standard speculative decoding with exact verification, a change of K alone should not change the greedy output, but this paper does not claim it and did not measure it. Our token-identical check must decide that for us.

## What transfers to us, and what does not
- Runtime choice of K from measured utility: transfers in idea. It needs no offline tuning (Sec. 5.6, 5.7), which fits a profile that is measured on each PC.
- Utility as a formula (Def. 4.1, Thm. 4.2): transfers. It gives a rule for when a draft pays for itself.
- Off switch at K=0 when utility is below 1 (Sec. 5.4): transfers. Our MTP drafts 2 tokens every step; on a bad prompt that may cost more than it earns.
- Their drafter overhead of 2 to 3% (Sec. 6): our MTP head is inside the model, so this number does not carry over.
- Their hardware and models: do not carry over. The workloads (math, code, extraction) are close to our chat use only loosely.
- The headline numbers: vLLM on a 48 GB card. Not transferable as numbers.

## Idea candidates
1. **Adaptive K per session (L7, inference loop).** Mechanism: measure utility = (tokens per step gain) / (step time ratio) over a short window, and move K in {0, 1, 2} (our MTP cap is 2; the paper's max was 3 static). Build: a small controller in the loop plus a timer around each step. Expected effect with our arithmetic: unknown, because our acceptance rate and step time are not measured yet. Illustration only: with acceptance a per draft position and K draft tokens, tokens per step G = 1 + a + ... + a^K (Lan, Eq. 8 to 9). At a = 0.7, K=2 gives G = 2.19; K=1 gives 1.70. If K=2 costs 1.3x the step time of K=1, its speed is 2.19/1.3 = 1.68 versus 1.70/1.0 = 1.70, so K=1 wins. That is where the controller decides. The 0.7 is an assumed value, not measured.
2. **Off switch for MTP when a step does not pay (L7).** Mechanism: K=0 when the measured gain falls under 1 at K=1. Build: one comparison in the loop. Expected effect: unknown; it bounds the loss on bad prompts, as the paper reports (worst case 5% vs 1.5x in their setting, Sec. 1). Not measured on our model.
3. **Test-and-set timing windows (L6, execution).** Mechanism: t=4 trials, S=16 set steps (Sec. 5.7). Build: a constant set. Expected effect: their gain from t=2 vs t=4 was 13% vs 20% on their setup (Sec. 7.5). Carry as a starting point to check, not a result.

## Open questions
- Whether K changes keep the output identical on our engine (our token-identical check decides).
- Whether the paper's utility model holds when the drafter is the model's own MTP layer, where draft cost is nearly zero.
- Full text was not read raw; section numbers are as the digest gave them.
