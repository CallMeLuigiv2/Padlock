# Check: llm-inference-unveiled-roofline.md (arXiv 2402.16363)

Checked against the full raw HTML (about 198k characters; the note only read the first 100k). Verdict: 23 claims checked; 17 confirmed, 3 wrong, 2 not in paper, 1 could not check. The "Lossless?" verdict is confirmed: the paper proposes no method; the "PTQ can lead to a certain degree of precision loss" quote is real, and "near-lossless" is the paper's own wording about SpQR. The idea-candidate arithmetic is correct and does not confuse 12 MiB per layer with per expert (it treats 12 MiB as the per-layer total).

| Claim | Status | Correction | Where |
|---|---|---|---|
| Authors Zhihang Yuan et al.; title | confirmed | | header |
| Submitted 26 Feb 2024, v4 exists | could not check | HTML carries no dates or version list | n/a |
| LLM-Viewer open-source | confirmed | github.com/hahnyuan/LLM-Viewer (footnote 3) | Sec 2.3 |
| Survey of parameter reduction, decoding, system/hardware | confirmed | Also model compression, hardware, and open challenges | Sec 3-7 |
| A6000 for the worked table; H100 and A100 mentioned | wrong (partly) | A6000 correct (Fig. 5, 6, Table 1). H100 is mentioned (INT4 and FP8 remarks). A100 does not appear anywhere | Sec 2.2, 3.1.1 |
| Models Llama-2-7B (Table 1), Llama-2-13B (Figs 7-9, 11), Llama-13B | confirmed | Llama-13b is only cited for "26 GB in FP16" | Table 1, Sec 3.1.1 |
| Batch 1 for Table 1 and Fig. 9 | confirmed | Table 1: seq 2048, batch 1. Fig. 9 is the prefill-time plot, batch 1. Fig. 8 is decode, seq 1024 | Table 1, Figs 8-9 |
| Intensity = ops / bytes; MAC = two ops | confirmed | Paper says "arithmetic intensity" (OPs/byte), not "operational" | Sec 2.2 and footnote 2 |
| No closed-form roofline equation; read from graph | confirmed | Two steps: plot roofline, analyse layers via graph position | Sec 2.2 |
| Decode q_proj: 34M ops, 34M bytes, intensity 1, max 768G | confirmed | memory-bound | Table 1 |
| Prefill q_proj: intensity 1024, max 155T | confirmed | 69G ops, 67M bytes | Table 1 |
| FP16 155 vs INT8 310 TOP/s on A6000 | confirmed | | Sec 3.1.1 |
| Decode bound qualitative: small batch memory-bound, large batch compute-bound | confirmed | | Sec 3.1.1, Fig. 8 |
| No decode-latency formula with weight-byte and KV-byte terms | confirmed | None found in the whole text | whole paper |
| LLM-Viewer inputs/outputs list | confirmed | 7-step workflow; web viewer and curves also stated | Sec 2.3, Fig. 1 |
| KV cache takes most memory above seq 50k, Llama-2-13b | confirmed | Batch size 1 | Fig. 11, Sec 3.1.1 |
| Quote: "PTQ can lead to a certain degree of precision loss" | confirmed | Exact: "PTQ can lead to a certain degree of precision loss as a consequence of the quantization process" | Sec 3.1.2 |
| SpQR called "near-lossless" | confirmed | "while maintaining near-lossless performance" | Sec 3.1.2 |
| "No method described as lossless" | wrong | The paper's speculative/parallel decoding material cites works titled "lossless" (reference list: "Lossless acceleration", "Draft & verify: Lossless...") and discusses lookahead decoding in Sec 4.2.2. It does not itself claim any method is lossless in prose, so the verdict is mostly right but the absolute statement is too strong | refs; Sec 4.2.2 |
| LLM-Viewer not MoE-aware; "no mention of experts" | wrong (as stated about the paper) | Paper has Sec 4.1.3 (MoE) and 4.1.4 (roofline analysis for dynamic parameter reducing: MoE/contextual sparsity have varying arithmetic intensity). Nothing says LLM-Viewer models experts | Sec 4.1.3-4.1.4 |
| 768 GB/s is an inference, not stated in the paper | confirmed | Paper never states 768 GB/s; A6000 spec is 768 GB/s | Table 1 |
| "Venue: not checked" / "limitations section unread" | not in paper | HTML shows no venue; the unread half covers sections 4-7 and references | n/a |
| Is there a MoE-specific roofline elsewhere? | not in paper | Only the qualitative remark in Sec 4.1.4 | Sec 4.1.4 |

## Idea-candidate arithmetic
- 2.3 GB / 504 GB/s = 4.56 ms; 1/4.56 ms = 219 tok/s (note says about 217, rounding from 4.6 ms; fine).
- 40 x 12 MiB = 480 MiB = 0.503 GB; 0.503 / 57.6 = 8.7 ms; 1/8.7 ms = 115 tok/s: all correct. The 12 MiB is correctly used as the per-layer total of the 8 active experts, not one expert.
- 36-40 tok/s = 25 to 27.8 ms (note says 25 to 28): fine.
- Idea 2 (bit-width ceiling scales with bytes): consistent with Sec 3.1.1 memory-access discussion.
