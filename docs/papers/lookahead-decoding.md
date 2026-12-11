# Lookahead Decoding: Break the Sequential Dependency of LLM Inference

> Note written by claude-haiku-5-5 on 2026-12-11 from the full HTML (https://arxiv.org/html/2402.02057v1), read through a summarizing fetch, not verbatim. Section, algorithm, table and appendix numbers are as the fetch reported them.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `lookahead-decoding-check.md` disagrees with this note, the check wins.

## Citation
Yichao Fu, Peter Bailis, Ion Stoica, Hao Zhang, "Break the Sequential Dependency of LLM Inference Using Lookahead Decoding", arXiv:2402.02057 (submitted 3 Feb 2024). The GitHub repo lists it as ICML 2024; not checked against the proceedings. Links: abstract https://arxiv.org/abs/2402.02057, full text https://arxiv.org/html/2402.02057v1, code https://github.com/hao-ai-lab/lookaheaddecoding (licence not checked), LMSYS blog post 21 Nov 2023 https://lmsys.org/blog/2023-11-21-lookahead-decoding/.

## The problem, in one paragraph
Autoregressive decoding makes one forward pass per token. Lookahead decoding treats decoding as solving a nonlinear system with Jacobi fixed-point iteration, and it generates and verifies n-grams inside the same step, with no draft model and no data store. The method aims to cut the number of decoding steps at the cost of more work per step.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | A100 80 GB (S1); 8x A100 40 GB NVLink (S2); RTX 3090 for one comparison | RTX 4070, 12 GB |
| CPU, RAM | not stated | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | LLaMA-2-7B/13B/34B, LLaMA-2-Chat, CodeLlama (dense) | Qwen4-35B-A3B (MoE) |
| Batch | 1 for the headline speedups (Section 5.1, 5.2) | 1 |
| OS, engine | not stated; Hugging Face-based | Windows, llama.cpp |

## How it works
1. **Jacobi decoding (Section 2, Eq. 3).** Decoding as a fixed-point iteration. Each iteration can fill several positions, often in the wrong places (Section 2, "Limitations of Jacobi Decoding").
2. **Lookahead branch (Section 3.1, Fig. 1, Algorithm 2).** A fixed 2D window: lookahead size W (future positions) and lookback size N (past Jacobi steps). It emits n-grams from the trajectory.
3. **Verification branch (Section 3.2, Algorithms 3 and 4).** Up to G candidate n-grams are checked in parallel; the paper sets G = W.
4. **N-gram pool (Algorithm 2, lines 27 to 30).** Earlier n-grams are cached. Candidates that start with the current last token are looked up for verification.
5. **Single pass (Section 3.3, Fig. 2).** Both branches share one forward pass through a custom attention mask, hard-coded into FlashAttention.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| End-to-end latency, S1 | 1.5x to 2.3x (code completion highest, 2.3x) | HF greedy | A100 80 GB, batch 1 | Section 5.1, Fig. 5 |
| MT-Bench, 7B, FlashAttention | 1.8x (text); 1.9x vs 1.07x for autoregressive with FA | | A100 | Section 5.2, Fig. 6 |
| Multi-GPU with Lookahead Parallelism | up to 4x on ClassEval; TP or PP alone 0.75x to 0.82x | | 8x A100 40 GB NVLink | Section 5.2 |
| Sampling, LLaMA-2-7B-Chat | 1.46x to 1.60x | | A100 | Table 2 |
| Ablation, MT-Bench (N,W,G)=(5,15,15) | 1.78x; prompt lookup 1.44x | | A100, FA | Table 3 |
| Tokens per step | 1.64x to 1.77x (Table 2); up to 2.05x (Table 3) | | | Tables 2, 3 |
| Extra FLOPs per step | about 120x (7B), 80x (13B), 56x (34B) | | | Section 5.5, Table 4 |

Note: the paper reports about 30% on RTX 3090 against over 50% on A100 for MT-Bench (section number not given in the fetched text; check the paper).

## Lossless?
The paper calls it an "exact, parallel decoding algorithm" and argues it preserves the output distribution (abstract; Section 3.2; Appendix B). For greedy decoding it says output "should not change in theory" (Appendix E). In practice the fetched text reports that in FP16, both Hugging Face greedy and Lookahead diverged from the baseline on a similar number of answers (35 to 44 of 160 MT-Bench turns), which the authors attribute to numerical error. In FP32, outputs matched on 160 turns. So: exact in theory, not token-identical in FP16. Under our rule the token-identical check would fail on FP16, and we would need FP32 accumulation or a stated tolerance.

## What transfers to us, and what does not
- **Batch-1 memory-bound regime.** The paper's gains come from spare FLOPs at batch 1 (Section 5.5). Transfers in kind: our decode is memory-bound too, so spare compute exists.
- **Extra FLOPs are not free for MoE.** A verification step of (W+G)(N-1) candidates pushes several tokens through the network; in a MoE those tokens touch more experts. The paper, being dense, does not count this. Unknown for us.
- **Scaling.** Returns diminish: linear step savings need exponentially more FLOPs per step (Section 5.5). Their fit uses alpha = 0.425 and f = 3.106 (fitted, loosely matched).
- **Lower-FLOP GPUs gain less.** About 30% on RTX 3090 vs over 50% on A100 (MT-Bench; section not given in the fetched text). Our 4070 is in between; expect a gain below the A100 figures.

## Idea candidates
1. **Layer L7 (inference loop): Lookahead-style n-gram pool on our decode, with FP32 or a fixed-order check.** Mechanism: generate and verify n-grams in one pass using the pool. Build: a custom attention mask and a pool in our fork, plus the token-identical check on FP16 (the paper's own run fails it). Expected effect, with the paper's numbers: tokens per step 1.64x to 2.05x (Tables 2 and 3); latency 1.5x to 2.3x on an A100 (Section 5.1). For us: a token's step reads the same weight bytes as a plain decode, plus the expert union of the extra candidates. If that union is 2x one token's experts, the expert-read term doubles and the ratio falls toward 1x; unknown until E16 measures expert counts per candidate batch.
2. **Layer L4 (routing): the n-gram pool is a cheap way to guess next tokens, so it can also guess next experts.** Mechanism: use the candidate n-grams to predict which experts a verification pass will need, and load them early. Expected effect: unknown.

## Open questions
- Does the paper's Appendix B give the FP32 vs FP16 match count in a form we can reproduce?
- Their latency figures are on A100. Our RTX 4070 is memory-bound on different terms; nothing measured.
- The "1.9x vs 1.07x" line in Section 5.2 is read as-is; check the figure before quoting it.
