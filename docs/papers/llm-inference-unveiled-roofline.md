# LLM Inference Unveiled: Survey and Roofline Model Insights

> Note written by claude-haiku-5-5 on 2026-12-11 from the full HTML (https://arxiv.org/html/2402.16363), read through a summarizing fetch, not verbatim. The fetch covered characters 0 to 100000 of about 207,000; the rest (later sections, limitations, conclusion) was NOT read.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `llm-inference-unveiled-roofline-check.md` disagrees with this note, the check wins.

## Citation
Zhihang Yuan et al., "LLM Inference Unveiled: Survey and Roofline Model Insights", arXiv:2402.16363 (first submitted 26 Feb 2024, cs.CL; later revision v4 exists). Venue: not checked. Links: abstract https://arxiv.org/abs/2402.16363, full text https://arxiv.org/html/2402.16363. Tool: LLM-Viewer, stated as open-source; licence not checked.

## The problem, in one paragraph
A survey of efficient LLM inference (parameter reduction, decoding algorithms, system and hardware optimisation), organised with a roofline model. The roofline tells whether each layer is limited by compute or by memory bandwidth, using operations per byte of memory traffic (arithmetic intensity). The authors built LLM-Viewer to produce these numbers for a given model, hardware and setting.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | NVIDIA A6000 for the worked table; H100 and A100 mentioned | RTX 4070, 12 GB |
| CPU, RAM | not the focus | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | Llama-2-7B, Llama-2-13B, Llama-13B (dense) | Qwen4-35B-A3B (MoE, 40 layers) |
| Batch | 1 for Table 1 and Fig. 9 | 1 |
| OS, engine | not stated | Windows, llama.cpp |

## How it works
1. **Operational intensity (Sec. 2.2).** Intensity = operations / bytes moved from memory. Each multiply-accumulate counts as two operations (footnote).
2. **Roofline (Sec. 2.2).** Attainable performance is the lower of the peak-compute line and the bandwidth line (slope = peak bandwidth) at the layer's intensity. The paper gives no closed-form equation; the bound is read from the graph.
3. **Decode bound (Sec. 3.1.1).** Qualitative only: at small batch, layers are memory-bound; at large batch the network is compute-bound. No latency formula with separate weight-byte and KV-byte terms is given.
4. **LLM-Viewer (Sec. 2.3, Fig. 1).** Inputs: architecture (per-layer operations, tensor shapes), hardware compute and bandwidth, batch size, prompt and generation lengths, and optimisation settings (bit-width, FlashAttention, decoding method). Outputs: per-layer bottlenecks, memory footprint, performance curves against batch size.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Decode q_proj, Llama-2-7B, seq 2048, batch 1 | 34M ops, 34M bytes, intensity 1, max 768 G | prefill q_proj intensity 1024, max 155 T | A6000 | Table 1 |
| FP16 vs INT8 compute | 155 TOP/s vs 310 TOP/s | | A6000 | Sec. 3.1.1 |
| KV cache share | more than most memory above seq 50k | | Llama-2-13b | Fig. 11 |

The 768 G value equals intensity 1 x 768 GB/s, which implies a bandwidth of 768 GB/s. The paper does not state this bandwidth in the text we read; this is our inference, not theirs. Check it against the A6000 spec before reusing it.

## Lossless?
Not a method this paper proposes; it is a survey and a model, so nothing in it changes output. The paper states that "PTQ can lead to a certain degree of precision loss" and calls SpQR "near-lossless". No method is described as lossless.

## What transfers to us, and what does not
- **Intensity and the two-line roof.** Transfers. For batch 1 decoding, each byte of weights read is used once, so intensity is about 1 operation per byte (matches Table 1). Our 12 GB and 504 GB/s give the same memory-bound regime.
- **Decode latency as bytes over bandwidth.** The paper does not state this as a formula. We must write it ourselves: a token reads its weight bytes once, so time >= bytes / bandwidth for each memory level it reads from. We take that from the roofline logic, not from a quoted equation.
- **LLM-Viewer.** Not MoE-aware in the fetched text: no mention of experts, routing or active parameters. Does not transfer as is.

## Idea candidates
1. **Layer L1 / W6 probe: a speed ceiling from bytes and bandwidth, computed by the probe.** Mechanism: the probe measures real bandwidth per memory level, reads the per-token byte counts from the model header (R05), and reports the ceiling. Build: a small function, no new kernel. Expected effect, with our numbers: always-used GPU bytes 2.3 GB / 504 GB/s = 4.6 ms per token, so the GPU-side ceiling is about 1 / 4.6 ms = 217 tok/s if the GPU did nothing else. Routed experts: 40 layers x 12 MiB = 480 MiB = 0.503 GB per token if none were cached; at 57.6 GB/s on paper that is 8.7 ms, a ceiling of about 115 tok/s from RAM alone. Measured warm speed is 36 to 40 tok/s (25 to 28 ms per token), so the gap is unexplained by these terms alone and needs E15b. The effect is a measurement tool, not a speedup.
2. **Layer L7: the quantisation effect on intensity.** Mechanism: lower bit-width reduces bytes per token and raises the speed ceiling in proportion. Expected effect: not applicable here, because the model's bit-width is fixed (the same weight file); this is a reminder that our "lossless" rule rules out changing it.

## Open questions
- Does the unread part (characters 100000 onward) include a limitations section for the roofline? Unknown from our read.
- Where does the 768 GB/s value come from? The paper does not say.
- Is there a MoE-specific roofline elsewhere (a follow-up)? Not searched.
