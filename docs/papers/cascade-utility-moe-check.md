# Check: cascade-utility-moe.md (arXiv 2506.20675)

Verdict: raw HTML text of arXiv 2506.20675v1 (17 Jun 2025) was read and searched. 31 claims checked: 27 confirmed, 4 wrong, 0 not in paper, 0 could not check. The core numbers (5%, 7 to 14%, 14% to 5%, 18%, 57% vs 39%, t and S sweep, R^2 99.4%, hardware, vLLM v0.6.6) are correct. The errors are in the "setting" table and a section number: the paper's main drafter is n-gram (not "other models"), batch size is stated (single-batch), the 3x/2.3x/2.6x numbers sit in Sec 2.3 not 2.2, and the "not confirmed" venue is actually MICRO 2025. Idea-candidate arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| arXiv 2506.20675v1, 2025 | confirmed | 17 Jun 2025 | title page |
| Authors and venue "not confirmed" | wrong | Saxena, Tsai, Taneja, Jaleel, Qureshi (Georgia Tech, NVIDIA Research); 58th IEEE/ACM MICRO, 18 to 22 Oct 2025, Seoul | header |
| Code: none linked; licence not stated | confirmed | No code or availability statement found; arXiv licence CC BY 4.0. The "on request" wording is indeed the other paper's | whole text |
| Speculation slows MoE up to 1.5x | confirmed | | Abstract; Fig 1(c) |
| Verification cost 3x math, 2.3x code, 2.6x extraction at K=7 | confirmed | Values right; section is 2.3 (Speculation with MoEs, Fig 4), not 2.2 | Sec 2.3, Fig 4 |
| Section given as 2.2 for those numbers | wrong | Sec 2.3 | Sec 2.3 |
| No static K wins everywhere | confirmed | Mixtral K=3: +39% code, 54% slowdown math | Sec 2.5 |
| GPU RTX 6000 Ada 48 GB; i9-14900K 24-core, 64 GB | confirmed | | Sec 3 Hardware |
| Models Mixtral, Phi-3.5, OLMoE, DeepSeek V1, Qwen-1.5 | confirmed | Mixtral/Phi/OLMoE FP8; DeepSeekV1/Qwen-1.5 FP16 | Sec 3, Table 1 |
| "Drafts are other models and EAGLE (Sec 7.3)" | wrong | Main results use n-gram speculation (no draft model) on all 5 MoEs; EAGLE only on Mixtral, since no pretrained drafter exists for the others | Sec 3; Sec 7.3 |
| Batch "not stated" | wrong | Stated: single-batch serving ("focus of this work") | Sec 2.1; Sec 3 Figures of Merit |
| vLLM v0.6.6 | confirmed | EAGLE results ported to v0.8.2 | Sec 6; Sec 7.3 fn 1 |
| Utility = ETR improvement over cost; TPOT_spec = TPOT_base/U | confirmed | | Def 4.1; Thm 4.2 |
| R^2 99.4% over 120 points | confirmed | 5 MoEs x 3 tasks x 8 K in [0,7] | Sec 4.1, Fig 8 |
| Test-and-set: M=4, t=4, S=16 | confirmed | M and t given as "e.g."; t=4, S=16 is the chosen config | Sec 5.3; Sec 7.5 |
| Start K = non-zero K with best recent utility | confirmed | | Sec 5.3 |
| Off switch: utility <1 sets K=0; retest every t+S | confirmed | If K is already 1, test exits early; cycle restarts at K=1 | Sec 5.4 |
| Back-off doubles S when K drops to 0 | confirmed | | Sec 5.5, Fig 11 |
| Hill-climb early-exit conditions | confirmed | utility drops across trials; K reaches 0; utility within 10% | Sec 5.6, Fig 12 |
| Drafter overhead 2 to 3% when spec is off | confirmed | For model-based drafters; n-gram has no KV state | Sec 6 |
| Worst-case slowdown 5% vs 1.5x | confirmed | Contributions also say 54% loss in static-K | Abstract; Sec 1 |
| Throughput +7 to 14% over static K | confirmed | Fig 13 caption says 7 to 15% | Abstract; Sec 1; Sec 9 |
| Back-off cuts worst case 14% to 5% | confirmed | | Sec 5.5; Sec 7.4 |
| Mixtral +18% vs best static K=2 | confirmed | TPOT improvement | Sec 7 |
| Code: Cascade 57% vs static K=3 39% | confirmed | Mixtral | Sec 7 |
| t=4,S=16: 20% avg; t=2: 13%; S=32: 4% | confirmed | Averages over seven Mixtral tasks vs no-speculation baseline | Sec 7.5 |
| Lossless NOT STATED | confirmed | No claim found; Sec 5.4 does say the sampler accepts causally | whole text |
| Arithmetic G(1)=1.70, G(2)=2.19 at a=0.7 | confirmed | 1+0.7; 1+0.7+0.49 | note Idea 1 |
| 2.19/1.3 = 1.68 vs 1.70, so K=1 wins | confirmed | 1.685 | note Idea 1 |
| Static K max 3 in paper | confirmed | Static K 1 to 3 as baselines | Sec 3 Baselines |
| Idea 3 gains 13% vs 20% | confirmed | | Sec 7.5 |

