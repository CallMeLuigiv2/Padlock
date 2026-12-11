# Fact-check: ktransformers.md

Checked against the full text of the paper, extracted with pypdf from the public PDF at https://madsys.cs.tsinghua.edu.cn/publication/ktransformers-unleashing-the-full-potential-of-cpu/gpu-hybrid-inference-for-moe-models/SOSP25-chen.pdf (SOSP '25, 16 pages). The note itself says it was not written from the text, so it makes few claims. 10 claims checked: 6 confirmed, 2 wrong, 1 not in paper, 1 could not check. The two errors: the note says the Tsinghua PDF cannot be read (it can be read as text now), and it says placement is "by arithmetic intensity (which experts stay on GPU)". In the paper, arithmetic intensity picks the CPU instruction kernel (AMX or AVX-512). The note's guess that Expert Deferral is not lossless is correct.

| Claim (short) | Status | Correction | Where in paper |
|---|---|---|---|
| Authors Hongtao Chen, Weiyu Xie, Boxin Zhang and others; corresponding author Mingxing Zhang | confirmed | First three contributed equally | Title block |
| SOSP 2025, 13 to 16 Oct, Seoul, DOI 10.1145/3731569.3764843 | confirmed | | Front page |
| No arXiv preprint exists | could not check | Not something the PDF can show | n/a |
| "Tsinghua PDF could not be read through the fetch tool" | wrong | The PDF downloads and pypdf extracts the text (about 80,000 characters). Possible fix: re-run the note from this file | SOSP25-chen.pdf |
| Problem: bottlenecked by CPU compute and CPU-GPU synchronisation, limits 671B DeepSeek-V3/R1, low-concurrency | confirmed | Matches the abstract wording | Abstract |
| Parts named: Expert Deferral, CPU kernels, async CPU-GPU scheduling, CUDA Graph | confirmed | Kernels are Intel AMX for prefill and AVX-512 for decode; the whole decode phase is one CUDA Graph | Sec 1, 3.2, 3.3 |
| "Placement by arithmetic intensity (which experts stay on GPU)" | wrong | Arithmetic intensity (ARI) selects the kernel: AMX for high-ARI prefill, AVX-512 for low-ARI decode. Placement is fixed: attention, shared experts and dense layers on GPU, routed experts on CPU. Offline popularity profiling is only mentioned for models without shared experts, "as done in Fiddler" | Sec 1 |
| Expert Deferral changes the math, so it is not lossless (the note's guess) | confirmed | Deferred experts' outputs are added one layer later. Paper: "slight changes in model behavior", average accuracy drop at most 0.5% (LiveBench 0.5% with 6 deferred of DS-3, vs 13.3% for skipping), scores within 2 points on HumanEval, MBPP, GSM8K, StrategyQA. Decode only. The system without deferral is called "full-accuracy" | Sec 1, 4.1, 6.3, Table 2, Fig 13 |
| "Do not assume the paper is lossless" | confirmed | The base system claims full accuracy, but no equality test is shown; deferral is the lossy part | Sec 1, 6.3 |
| Also integrated into SGLang (lmsys.org, 2025-10-22) | not in paper | The paper says it is "widely adopted" and runs on "hundreds of machines"; SGLang is not mentioned | n/a |

Facts the note marked "not checked", from the paper (for the next rewrite):
- Hardware: dual-socket, 2 x Xeon Platinum 8452Y (36 cores each), 1 TB DDR5 per socket, 220 GB/s intra-socket and 125 GB/s cross-socket. GPUs: A100 40 GB and RTX 4080 16 GB, PCIe 4.0 (32 GB/s). Sec 6.1.
- Models: DeepSeek-V3-0324 (671B, 256 routed, top-8), DeepSeek-V2.5-1210 (236B, 160, top-6), Qwen2-57B-A14B (57B, 64, top-8). BF16 on A100; Int4 / Int8 on the RTX 4080. Batch size 1. Table 1, Sec 6.1.
- Headline: 4.62 to 19.74x prefill and 1.25 to 4.09x decode over existing systems (Fiddler, llama.cpp); Expert Deferral adds up to 45% decode throughput. Abstract, Sec 6.2, 6.3.
- Code: github.com/kvcache-ai/ktransformers, about 11,000 lines of C++ and 2,000 of Python. No code licence stated; the paper itself is CC BY 4.0.
