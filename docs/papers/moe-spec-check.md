# Check: moe-spec.md (arXiv 2602.16052)

Verdict: raw HTML text of arXiv 2602.16052v1 (17 Feb 2026) was read in full and searched for every claim. 28 claims checked: 26 confirmed, 2 wrong, 0 not in paper, 0 could not check. The numbers, section and equation references, hardware, and the "Lossless? NO" verdict all hold. The two errors are small: the draft model for Mixtral is EAGLE, not EAGLE-3, and the "about 95%" Qwen3 quality figure is tied to a specific speedup, not to the maximum. The note's open items (Eq. 5 to 8 bodies, Table 1) are now resolved. Idea-candidate arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| Citation, arXiv id, 2026, McDanel et al. | confirmed | Bradley McDanel (Franklin and Marshall) plus 3 Meta Reality Labs authors; v1 17 Feb 2026 | Title page |
| Base codebase EAGLE-3, SafeAILab/EAGLE link | confirmed | | Sec 4.1 Implementation, footnote 2 |
| MoE-Spec code not linked; licence not stated | confirmed | Only the EAGLE repo is linked; the arXiv licence is the only licence text | whole text |
| A100 80 GB | confirmed | | App A, Table 2 |
| 1 GPU OLMoE and Qwen3, 2 GPUs Mixtral | confirmed | | App A, Table 3 |
| CPU and RAM not stated | confirmed | | whole text |
| OLMoE 64/k=8, Qwen3-30B-A3B 128/k=8, Mixtral 8/k=2 | confirmed | | Sec 4.1 Models |
| FP16, PyTorch 2.1, CUDA 12.1, one request | confirmed | "single-request" stated in Limitations | App A Reproducibility; Sec 6 |
| "EAGLE-3 drafter" for all models | wrong | Mixtral uses EAGLE (not EAGLE-3) with 2 GPUs; OLMoE and Qwen3 use EAGLE-3. Table 1 labels the Mixtral baseline "EAGLE" | App A Table 3; Table 1 |
| Verification loads union of top-k experts | confirmed | | Sec 3.1, Eq. 3 |
| Static Eq. 4, router Eq. 5 (default), oracle Eq. 6 | confirmed | | Sec 3.2 |
| Truncation Eq. 7, substitution Eq. 8 (default) | confirmed | | Sec 3.3 |
| "Every token gets k experts under substitution" | confirmed | Quote: "Every token receives exactly k experts, though they may differ from natural routing" | Sec 3.3 |
| Algorithm 1 in App B | confirmed | | App B |
| Tree 63 tokens; sweep 3 to 511 | confirmed | | Sec 4.1; App A Table 2; Fig 4 |
| 10 to 30% above EAGLE-3 at comparable quality | confirmed | | Abstract, Sec 1 |
| Mixtral MBPP T=0: 2.3x vs EAGLE 1.7x | confirmed | Paper adds "35% relative improvement" | Sec 4.2, Table 1 |
| Avg gain Mixtral 27%, Qwen3 16%, OLMoE 6% | confirmed | | Sec 4.2 |
| Acceptance length down 1.4% on average | confirmed | | Sec 4.2 |
| Tree 255: EAGLE-3 54 experts 1.85x; MoE-Spec 32 experts 2.1x | confirmed | Fig 4 is on OLMoE at B=32 | Sec 4.3; Fig 4 caption |
| Selection overhead 2 to 3% | confirmed | Repeated in Limitations | Sec 4.3; Sec 6 |
| Qwen3 about 95% at max speedup | wrong | Paper: "approximately 95% quality even at 2.0x speedup"; Fig 3 is T=1, averaged over five benchmarks. It is not stated as the maximum speedup | Sec 4.2, Fig 3 text |
| Mixtral about 78% at max speedup | confirmed | | Sec 4.2, Fig 3 text |
| Reconstruction error (Sec 4.5) | confirmed | Oracle matches Router error with 25% fewer experts (B=24 vs 32, both 3.2%) | Sec 4.5, Fig 6 |
| Lossless? NO | confirmed | Truncation and substitution change MoE output; paper measures quality, not identity. Footnote 3: EAGLE uses q(x)=1, giving a distribution shift at T=1 even for the baseline | Sec 3.3; Sec 4.1 fn 3 |
| Arithmetic U(2)=15.75, U(3)=23.3 (256 experts, k=8, uniform) | confirmed | 256x(1-0.96875^2)=15.75; ^3 gives 23.26 | note Idea 1 |
| Arithmetic U(2) 11.5 to 13.3 from Lan u(2) 0.72 to 0.83 | confirmed | 16x0.72=11.52; 16x0.83=13.28 | note Idea 1 |
| Lan Table 1 union share u(2) 0.72 to 0.83 | confirmed | Checked in the Lan paper raw text | arXiv 2610.34440 Table 1 |

Open items from the note: Eq. 4 to 8 bodies and the Table 1 MBPP/Mixtral numbers were read raw and match. Per-benchmark Table 1 rows other than the Mixtral MBPP cell were not individually audited, because the note does not quote them.
