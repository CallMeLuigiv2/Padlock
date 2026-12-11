# R02 fact-check

Checked by a second model on 2026-12-11 against arXiv abstract pages (all opened), the ICLR page, the MADSys page, the LMSYS and NVIDIA blogs, and the Ban&Pick and MatMoE HTML text. About 62 claims checked: 33 confirmed, 3 wrong, 14 not in source (usually because the abstract does not contain the detail, so the claim may still be true in the full paper), 5 uncited or unverifiable, 0 does-not-exist, 0 unreachable. Every paper in the report exists, with the stated authors. The real problems: ProMoE's speedup numbers are wrong, the MoE-SpeQ paper was renamed Specter and its headline number changed, and several "per snippet" details (hardware, extra numbers) are not on the abstract pages. The Fiddler "ICLR 2024 page" aside is wrong. "Gaps" section: see the last block; gap 4 is already covered by merged llama.cpp work (see R03-check).

Statuses: C confirmed, W wrong, N not in source (cited page does not say it), U uncited or unverified.

| Claim | Status | Note / correction | Source |
|---|---|---|---|
| Fiddler: title, authors, ICLR 2025 | C | Authors match. | arxiv.org/abs/2402.07033 |
| Fiddler: 1.26x single-batch, 1.30x prefill, 11.57x beam | C | v3 abstract. | same |
| Fiddler: "ICLR 2024 page: over 3 tokens/s" | W | The page is ICLR 2025 and gives no tokens/s figure. | proceedings.iclr.cc (hash 8cd1ce03...) |
| Fiddler: earlier text cites ~8.2x and 10.1x | U | Not on the abstract or ICLR page. Not checked in v1. | n/a |
| Fiddler: code github.com/efeslab/fiddler | C | Repo exists. | gh repo efeslab/fiddler |
| MoE-Infinity: title, authors, 3.1-16.7x vs vLLM, Ollama, DeepSpeed, BrainStorm | C | v3 abstract. | arxiv.org/abs/2401.14361 |
| MoE-Infinity: Edinburgh | N | Affiliation not on the page. | same |
| MoE-Infinity: code TorchMoE/MoE-Infinity | C | Redirects to EfficientMoE/MoE-Infinity, the link the arXiv page gives. | github.com/EfficientMoE/MoE-Infinity |
| HOBBIT: title, 8 authors (report gives "Tang, Liu, et al."), 9.93x decode vs state-of-the-art offloading | C | Baselines unnamed in abstract. Also: implemented on llama.cpp (not in report). | arxiv.org/abs/2411.01433 |
| HOBBIT: Mixtral and Phi-MoE on Jetson Orin and RTX 4090 | N | HOBBIT's page names no devices. The RTX 4090 / Jetson numbers in the MatMoE abstract are MatMoE's own. | arxiv.org/abs/2611.01704 |
| HOBBIT: 3-4x on desktop GPUs per third party | U | No source found. | n/a |
| HOBBIT: not lossless (low precision) | C | Abstract says cache-miss experts are replaced by low-precision versions. | arxiv.org/abs/2411.01433 |
| HOBBIT: no released code; MatMoE built a simulator | C | MatMoE sec 5.4: "Since HOBBIT does not provide its source code, we implement a simulator." | arxiv.org/html/2611.01704 |
| ProMoE: title, authors | C | | arxiv.org/abs/2410.22134 |
| ProMoE v3: 1.78x avg (up to 2.48x) prefill, 1.34x (up to 1.79x) decode | W | Current v3 abstract: prefill 2.20x avg (up to 3.21x), decode 2.07x avg (up to 5.02x), vs "existing offloading solutions". The report's numbers match neither v3. | arxiv.org/abs/2410.22134v3 |
| ProMoE v1: ~2.13x / 2.84x | U | v1 not opened. | n/a |
| ProMoE: code github.com/promoe-opensource/promoe | C | Repo exists, though the arXiv page lists no code link. | gh repo |
| ProMoE: integrated in transformers and llama.cpp | U | Search summary only. | n/a |
| AdapMoE: authors (six, report says "Zhong and five") | C | Zhong, Liang, Wang, Wang, Huang, Li. | arxiv.org/abs/2408.10284 |
| AdapMoE: 1.35x; 25% fewer activations | C | Abstract also says "no accuracy degradation"; "not lossless" is still fair (it changes expert count). Baseline unnamed; "vs existing expert-management methods" is not on the page. | same |
| AdapMoE: code PKU-SEC-Lab | C | github.com/PKU-SEC-Lab/AdapMoE | same |
| MoE-Lightning: authors, 10.3x, Mixtral 8x7B on one 16 GB T4, 8x22B and DBRX on 2-4 T4 | C | | arxiv.org/abs/2411.11217 |
| MoE-Lightning: ASPLOS 2025 | N | arXiv page lists no venue. Not verified elsewhere. | same |
| MoE-Lens critiques MoE-Lightning's model | N | Abstract says only that earlier models had "limited scope"; MoE-Lightning not named. | arxiv.org/abs/2504.09345 |
| Pre-gated MoE: title, ISCA 2024, KAIST/USTC/MSR | N | Page lists no venue or affiliations. Authors (Hwang, Wei, Cao, ...) exist. | arxiv.org/abs/2308.12066 |
| Pre-gated: 23% overhead, 4.2x lower peak memory | N | The abstract has no numbers. | same |
| Pre-gated: needs training changes, not lossless | C | The abstract describes a "novel pre-gating function". | same |
| EdgeMoE: bitwidth adaptation + predictive preloading; authors "not verified" | C | Authors: Yi, Guo, Wei, Zhou, Wang, Xu. Current title is "Empowering Sparse LLMs on Mobile Devices". Code: UbiquitousLearning/mllm. | arxiv.org/abs/2308.14352 |
| SwapMoE: ACL 2024, Kong et al., 14.2 to 4.7 GiB, ~50% latency, Rouge-2 drop 0.041 | C | | arxiv.org/abs/2308.15030 |
| ExpertFlow 2510.26730: stall time under 0.1% of baseline | C | Authors: Shen, Chu, Zhang et al. | arxiv.org/abs/2510.26730 |
| ExpertFlow 2410.17954: 93.72% memory, up to 10x | C | First author Xin He. | arxiv.org/abs/2410.17954 |
| KTransformers: SOSP 2025, DOI, Chen et al., Tsinghua MadSys | C | | madsys.cs.tsinghua.edu.cn/publication/ktransformers-... |
| KTransformers: Expert Deferral (report: unverified) | C | In the abstract. It can cost accuracy: up to 1.45x throughput, average drop at most 0.5%. So not strictly lossless. | same |
| KTransformers: 671B DeepSeek-V3/R1 | C | | same |
| KTransformers: "up to 4x decode" (SGLang blog) | C | Baselines unnamed; hardware Xeon 8452Y + A100 40 GB / RTX 4080 16 GB. Paper abstract: 1.25-4.09x decode, 4.62-19.74x prefill. | lmsys.org/blog/2025-10-22-KTransformers |
| PowerInfer-2: Xue et al., 11.68 tok/s on 47B | C | Abstract also says up to 27.8x and negligible accuracy loss. "TurboSparse-Mixtral-47B" not named on the page. | arxiv.org/abs/2406.06282 |
| SP-MoE exists | C | 1.07-3.5x TPOT. | arxiv.org/abs/2510.10302 |
| MoE-SpeQ: up to 2.34x on Phi-MoE | C | True for v1. v3 is retitled "Specter": 1.50x average, peak 1.88x. Use the version you cite. | arxiv.org/abs/2511.14102 (v1 and v3) |
| SpecMoEOff: Wang et al., Aug 2025, up to 2.5x, hardware not stated | C | | arxiv.org/abs/2508.21706 |
| HeteroMoE: Xu et al., H100/A6000, DeepSeek-R1 and Kimi-K2, 1.16-4.40x, no code link | C | | arxiv.org/abs/2611.40668 |
| Efficient CPU-GPU Collaborative Inference (2512.16473) | C | Abstract says code is on GitHub. | arxiv.org/abs/2512.16473 |
| DALI (2602.03495) | C | | arxiv.org/abs/2602.03495 |
| MoBiLE: up to 1.72x, slight output change | C | Range 1.60-1.72x, ASP-DAC 2026. | arxiv.org/abs/2510.12357 |
| MoE-Spec: McDanel et al., Feb 2026, 10-30% over EAGLE-3, not lossless | C | | arxiv.org/abs/2602.16052 |
| Ban&Pick: up to 6x average per layer; L4E48 active on all tasks | C | Sec 3.1 of the HTML. Also: a code expert (L29E91) is active 66.9% on code. Profiled math, code, general reasoning. | arxiv.org/html/2509.06346 |
| HeteroMoE: top 30% of experts get 52-57% of activations | N | Not in the abstract (report already flags this). | arxiv.org/abs/2611.40668 |
| DBES (2605.18498) Qwen3-30B and Qwen3-235B domain findings | N | Paper exists; abstract has none of these details. | arxiv.org/abs/2605.18498 |
| MoE-Sieve (2603.24044): OLMoE, code lowest entropy, Qwen shared experts | N | Paper exists, single author. Abstract says routing is skewed (top 25% of experts) but names no models and has no entropy or code claim. | arxiv.org/abs/2603.24044 |
| "What Gets Activated" (2601.10159): generalist experts | N | Abstract covers domain and driver experts, not generalists. | arxiv.org/abs/2601.10159 |
| Verifying k drafts loads the union of experts (MoE-Spec, DraftExpert, SpecMoEOff) | C | DraftExpert (2607.24434) abstract states it. "Unique experts approach the total as the tree grows": abstract only says large trees activate many. | arxiv.org/abs/2607.24434 |
| 2610.38981: 4 tokens on Qwen3-30B load ~2.4 x k vs 3.6 x k uniform | N | Paper exists (NeurIPS 2026). Abstract confirms overlap lowers unique experts, but not these figures or the model. | arxiv.org/abs/2610.38981 |
| NVIDIA blog: 4-token verify can hit 32 experts vs 8; synthetic workloads overestimate | C | | developer.nvidia.com/blog/3-ways-to-boost-moe-inference-on-nvidia-dgx-spark/ |
| Nemotron 3 Super uses MTP layers | C | Abstract: "MTP layers for inference acceleration". No offloading study in the abstract. | arxiv.org/abs/2604.12374 |
| "Not found: paper on llama.cpp --override-tensor study" | U | Not contradicted. | n/a |

## Gaps section (opinions, not scored)

- Gap 1 (batch 1, fine-grained MoE, one small GPU): partly covered. MoE-Infinity targets batch size 1 on personal machines; DALI targets local PCs; 2512.16473 and Specter target single-request consumer settings. None is shown to be 128-256 experts on 12 GB, so the narrower claim may stand.
- Gap 2 (MTP head plus offloading): not contradicted. DraftExpert is self-speculative with a trained draft expert per layer, close but not an existing MTP head.
- Gap 4 (llama.cpp hot-expert placement has no measured study): the mainline feature exists and is merged (`--moe-cache-mib`, PR #29887). Authors report 1.57-2.20x. See R03-check. A peer-reviewed study is still absent as far as I found.
- Gap 5 (skew tables for Qwen code vs chat): Ban&Pick profiles Qwen3-30B-A3B on math, code and general tasks with per-expert findings, so a published partial exists, though not a top-k coverage table.
- Gap 6: HOBBIT having no code is confirmed.
