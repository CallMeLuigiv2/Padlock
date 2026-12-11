# Check: lookahead-decoding.md (arXiv 2402.02057)

Checked against the raw arXiv HTML (v1), including appendices. Verdict: 30 claims checked; 24 confirmed, 4 wrong, 2 not in paper. Lossless verdict: mostly right. The abstract says "an exact, parallel decoding algorithm", and the contributions say "lossless". Appendix E says that in theory greedy output is unchanged, but "Lookahead Decoding's output does not perfectly align with the huggingface's implementation of greedy search in practice", attributed to numerical accuracy. The FP32/FP16 numbers in the note are right (FP32 baseline; FP16 HF 35/160 without FA and 42/160 with FA; Lookahead 35-44/160), with one quote error (below). Idea arithmetic is internally correct; the 12 MiB figure is not used here.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Title/authors; submitted 3 Feb 2024 | confirmed | Title: "Break the Sequential Dependency of LLM Inference Using Lookahead Decoding". Date not in HTML text | header |
| ICML 2024 | not in paper | Only "Keywords: Machine Learning, ICML" appears; no proceedings check possible | header |
| LMSYS blog 21 Nov 2023 | not in paper | Not in the HTML | n/a |
| Jacobi decoding as fixed-point iteration, Eq. 3 | confirmed | | Sec 2, Eq. 3 |
| Jacobi puts tokens in wrong positions | confirmed | "Limitations of Jacobi Decoding" | Sec 2 |
| 2D window, W lookahead, N lookback (past Jacobi steps) | confirmed | Uses N-1 past steps; Alg. 2 | Sec 3.1 |
| Verification: G candidates; paper sets G = W | confirmed | "In practice, we simply set G = W" | Sec 3.2, Table 4 caption |
| Algorithms 3 and 4 verification | confirmed | Alg. 3 greedy, Alg. 4 sampling | App. A |
| N-gram pool, candidates start with current last token | confirmed | Alg. 2 lines 27-30 are in the pool-update region | Sec 3.2, Alg. 2 |
| One pass via custom attention mask, hard-coded into FlashAttention | confirmed | Gives about 20% end-to-end speedup over PyTorch | Sec 3.3, Fig. 2 |
| Setup: A100 80 GB (S1); 8x A100 40 GB NVLink (S2); RTX 3090 | confirmed | Also 70B on 2 A100 (PP). All FP16, batch 1 unless specified | Sec 5 |
| Models LLaMA-2-7B/13B/34B, Chat, CodeLlama | confirmed | Also 70B | Sec 5 |
| Latency 1.5x to 2.3x, code highest 2.3x, S1 | confirmed | vs HF greedy; smaller models speed up more | Sec 5.1, Fig. 5 |
| MT-Bench 7B with FA: 1.8x; 1.9x vs 1.07x | confirmed | 1.9/1.07 = 1.8x | Sec 5.2, Fig. 6 |
| Up to 4x on ClassEval with LP on 8 GPUs; TP/PP 0.75x-0.82x | confirmed | | Sec 5.2 |
| Sampling, LLaMA-2-7B-Chat speedups 1.46x-1.60x | confirmed | CNN 1.46x/1.57x, XSum 1.50x/1.60x | Table 2 |
| Ablation (5,15,15): 1.78x; prompt lookup 1.44x | confirmed | S=1.96; with prompt as reference 1.88x, S=2.05 | Table 3 |
| Tokens per step 1.64x-1.77x (Table 2), up to 2.05x (Table 3) | confirmed | Compression ratio S | Tables 2, 3 |
| Extra FLOPs about 120x (7B), 80x (13B), 56x (34B) | confirmed | (W+G)(N-1) with W=G=15,10,7 and N=5; 120, 80, 56 | Sec 5.5, Table 4 |
| About 30% RTX 3090 vs over 50% A100 (MT-Bench), "section not given" | confirmed | It is Sec 5.5 (Discussion and Limitation), Fig. 8 | Sec 5.5, Fig. 8 |
| "should not change in theory" quoted from Appendix E | wrong (quote) | Verbatim: "Theoretically, Lookahead Decoding does not change the output generation of greedy search due to the verification mechanism." | App. E |
| "Exact, parallel decoding algorithm" quote | confirmed | | Abstract |
| FP16: HF greedy and Lookahead diverge on a similar count (35-44 of 160) | confirmed | HF 35 (no FA), 42 (FA); Lookahead 35-44. Baseline is HF FP32 greedy, LLaMA-2-7B-Chat | App. E |
| FP32: Lookahead outputs match on 160 turns | confirmed | 1, 4 and 8 GPUs all match the FP32 HF baseline | App. E |
| alpha = 0.425, f = 3.106 "fitted, loosely matched" | wrong | The paper says "when we assume a setting with alpha = 0.425 and f = 3.106"; they are assumed, not fitted | Fig. 4(b) caption |
| "Linear step savings need exponentially more FLOPs" | confirmed | | Sec 5.5, Sec 4 |
| Batch 1 headline "(Section 5.1, 5.2)" | wrong (section) | The batch-1 statement is in the Sec 5 setup text, not 5.1/5.2 | Sec 5 intro |
| Paper dense-only; does not count MoE expert union | confirmed | Dense LLaMA only | Sec 5 |
| Lookahead verify "(W+G)(N-1) candidates" | wrong (wording) | These are per-step input tokens, not candidate n-grams (candidates are at most G) | Sec 5.5 |
| Appendix B gives FP32 vs FP16 counts? | confirmed (answer) | No: Appendix B is the distribution proof; the counts are in Appendix E | App. B, E |

## Idea-candidate arithmetic
- Expected-effect numbers (1.64x-2.05x tokens/step; 1.5x-2.3x latency) match the tables. 
- The "expert union is 2x" step is a stated hypothetical. No per-expert vs per-layer error.
