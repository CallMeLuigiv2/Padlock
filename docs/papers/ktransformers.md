# KTransformers: Unleashing the Full Potential of CPU/GPU Hybrid Inference for MoE Models

> Note written by Haiku 5.5 on 2026-12-11. NOT from the full text. The paper was not reachable as text: arXiv has no preprint (the search found none); the ACM page returned HTTP 403; the Tsinghua PDF could not be read through the fetch tool (it returned the raw PDF bytes, not text). This note is limited to what the search snippet and the project summaries support, and it says so where it applies.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `ktransformers-check.md` disagrees with this note, the check wins.

## Citation
Hongtao Chen, Weiyu Xie, Boxin Zhang and others; corresponding author Mingxing Zhang. SOSP 2025 (13 to 16 October 2025, Seoul), DOI 10.1145/3731569.3764843. Links: ACM DOI (403 to our fetch), PDF at https://madsys.cs.tsinghua.edu.cn/publication/ktransformers-unleashing-the-full-potential-of-cpu/gpu-hybrid-inference-for-moe-models/. Code licence and language: not checked. KTransformers is also integrated into SGLang (per a search summary of lmsys.org, 2025-10-22).

## The problem, in one paragraph
Per the search summary of the abstract: hybrid CPU/GPU inference for MoE is limited by CPU compute and by CPU-GPU synchronization, which limits how large models (the summary names DeepSeek-V3/R1, 671B) can run. The paper targets low-concurrency serving. This is from a secondary summary, not the abstract text.

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | not checked | RTX 4070, 12 GB |
| CPU, RAM | not checked | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | not checked (search summary names DeepSeek-V3/R1) | Qwen4-35B-A3B |
| Batch | low concurrency per search summary | 1 |
| OS, engine | not checked | Windows, llama.cpp |

## How it works
Not verified. The search summary names these parts, without section numbers: an "Expert Deferral" mechanism, CPU kernels, CPU-GPU asynchronous scheduling, CUDA Graph use, and placement by arithmetic intensity (which experts stay on GPU). Each needs the paper text before it can be described.

## What they measured
Not available. No numbers were read.

## Lossless?
Not verified. The search summary gives no claim about output equivalence. Do not assume the paper is lossless.

## What transfers to us, and what does not
Cannot be judged without the paper text. One thing we can say from the two parts we know: placement by arithmetic intensity is about where the work runs, not what it computes, so it would be lossless in the same sense as Fiddler. "Expert Deferral" changes when an expert's output is added to the residual stream, which would change the math. If the paper's Expert Deferral does that, it is not lossless under our definition, and we would need our own token-identical check before any use. That is a guess from the name, and it must be checked against the text.

## Idea candidates
None written. Any idea needs the paper text first. Expected effect: unknown.

## Open questions
- Get the full text. Options: the PDF pasted as text (for example, from pdftotext run by the owner), an authenticated ACM copy, or the SGLang and KTransformers project docs, which are a second source and not the paper.
- What exactly is Expert Deferral, and does it change the output?
- Which placement rule, and does it match the arithmetic-intensity reasoning in HeteroMoE (paper 5)?
