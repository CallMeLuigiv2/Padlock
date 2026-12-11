# specter.md fact-check (arXiv 2511.14102v3, 22 Oct 2026, raw HTML read)

Verdict: about 28 claims checked: 24 confirmed, 3 wrong, 1 could not check. All measured numbers (TPOTs, ablation, hit rates, hidden-latency ratios, Table 6, 90.8%, 96.63%, 43%) are right. The three errors are all "not stated" claims that the paper contradicts: it is an ASPLOS '27 paper, it gives a code link, and the note's Table 4 section number is off. The "Lossless?" verdict (claimed lossless, distribution-preserving; token identity at temperature 0 not shown) is correct and fairly worded. Idea-candidate arithmetic does not confuse per-expert and per-layer sizes.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Versions v1 18 Nov 2025, v2 20 Oct 2026, v3 22 Oct 2026 | could not check (v3 confirmed) | HTML header shows v3, 22 Oct 2026 only | header |
| Venue: not stated | wrong | "Proceedings of the 32nd ACM International Conference on ASPLOS (ASPLOS '27), April 11-15, 2027, Heraklion, Greece"; DOI 10.1145/3845814.3850026 | header |
| Code: not stated | wrong | "Our code is available at https://github.com/wwwwwf/specter_asplos"; Appendix A covers the artifact | Abstract, App. A |
| Name "MoE-SpeQ" not in paper | confirmed | Not found | whole paper |
| A100 40 GB | confirmed | | Sec. 4.1.1 |
| Xeon Silver 4310, 256 GB, PCIe 4.0 x16, 31.5 GB/s | confirmed | "theoretical bandwidth of 31.5 GB/s for H2D"; 24-core CPU | Sec. 4.1.1 |
| Models Phi-3.5-MoE, Qwen1.5-MoE, DeepSeekV2-Lite | confirmed | Table 2: 41.9B / 14.3B / 15.7B total; 32 / 24 / 26 MoE layers | Table 2 |
| Batch 1 primary, B = 1 to 32 | confirmed | | Sec. 4.2.1, 4.2.2 |
| Draft = GPTQ INT4; experts INT4 group 128; attention, gate, shared experts FP16 and shared | confirmed | Non-expert tensors are shared between draft and target | Sec. 3.2.1, 4.1.2 |
| K swept over {2..32}; K = 16, 8, 16 | confirmed | Set is {2,4,6,8,12,16,20,24,32}, 25 prompts x 3 runs, picked by mean TPOT | Sec. 3.2.2, Fig. 7 |
| Draft acceptance 96.63% | confirmed | Mean measured alpha; E[A] = 28.7; motivates K_max = 32 | Sec. 3.2.2 |
| Eq. 2 activation counters | confirmed | ELB_cnt over draft tokens and layers | Sec. 3.3.1 |
| Top-M per layer, M = cache capacity | confirmed | | Sec. 3.3.1 |
| Three phases: cold start, overlap, cleanup; adaptive chunks; separate CUDA I/O stream | confirmed | | Sec. 3.3.2, Fig. |
| Target routing authoritative; hits to compute, misses to I/O queue; protected until tokens done | confirmed | | Sec. 3.3.3 |
| One causally masked verify pass; only accepted KV extends cache | confirmed | | Sec. 3.2.3 |
| Fused INT4 draft kernel, expert-grouped verify GEMMs | confirmed | 3.4.1 and 3.4.2 | Sec. 3.4 |
| Avg 1.50x, up to 1.88x TPOT vs SpecMoEOff | confirmed | Single-request, high- and low-memory settings, 5 datasets; baseline is SpecMoEOff | Abstract, Sec. 4.2.1 |
| Phi-3.5: 163.3 ms vs SpecMoEOff 292.1, Transformers 960.6 | confirmed | Quoted from the high-memory setting (note omits that); Mixtral-Offloading-SM 295.1, vLLM 297.5 | Sec. 4.2.1 |
| Qwen1.5-MoE 35.3 ms vs 66.4 ms | confirmed | | Sec. 4.2.1 |
| Ablation DeepSeekV2-Lite 69.2 / 83.5 (1.21x) / 94.4 (1.36x) / 130.4 (1.88x) | confirmed | Cumulative: w/o PIO, + SIC, + SEE. Coincidence: 1.88x here is a different number from the abstract's 1.88x | Table 5b |
| Hit rate 99.85 / 98.62 / 96.25% at 16, 24, 32 GB | confirmed | DeepSeekV2-Lite, GPU budgets | Sec. 4.4, Fig. 17 |
| Hidden 55.5 / 60.5 / 22.4% (DS, Qwen, Phi) | confirmed | Phi: 467.9 of 2089.2 ms | Table 5a |
| Table 6: TPOT 63.0 to 84.2, accuracy 1.000 to 0.410, 1.34x | confirmed | | Table 6, Sec. 4.6 |
| INT4 vs FP16 top-4 match 90.8% mean, Qwen1.5-MoE | confirmed | Table 1 mean 90.82 (GPTQ, native top-k); other models: Phi 96.50, DS 96.33 | Sec. 2.2, Fig. 2, Table 1 |
| Table 4: 43% less memory, Qwen1.5-MoE, 12K context | confirmed (section wrong) | Note cites Sec. 3.2.1; it is in Sec. 4.3. Totals 13.40 GB to 7.68 GB | Sec. 4.3, Table 4 |
| Standard speculative sampling preserves distribution | confirmed | | Sec. 3.2.3 |
| "strict mathematical equivalence" for reordering | confirmed | | Sec. 3.4.2 |
| Sec. 5.3: aggressive quantization can degrade quality | confirmed | One sentence in related work | Sec. 5.3 |
| No limitations section | confirmed | | whole paper |
| Draft is "4-bit copy of the target" with the 90.8% match meaning drafter routing differs on about 9% of top-4 | confirmed | | Sec. 2.2 |

## Idea-candidate arithmetic
- "23.3 experts per layer for a 3-token verify": 256 x (1 - (248/256)^3) = 23.26. Correct for E=256, K=8 under uniform routing; the "8 experts per layer for one token" is right.
- Table 6: 84.2 / 63.0 = 1.337, stated as 1.34x: correct.
- No MiB figure is used here, so the per-layer vs per-expert confusion does not arise.
- The note's "their best K (8 to 16)": confirmed (16, 8, 16).
