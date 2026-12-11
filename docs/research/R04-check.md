# R04 fact-check (Qwen4-35B-A3B and mix-31g)

Verdict: 39 claims checked against the cited pages and the local header (`data/mix-31g-header.txt`). 29 confirmed, 7 wrong, 1 not in source, 2 uncited. The architecture and publisher numbers are accurate. The errors are in section 2 (bytes per token) and in the "unknown" quant types: the header gives the real types, and they are heavier than the report assumed (shared expert Q8_0, head Q6_K, attention Q8_0, not 4.5 bits). Real per-token read is about 2.4 GB, not 1.5 GB. Two paper citations are also wrong (one is mis-described, one does not show the claim). Where report and header disagree, the header wins; it is marked "HEADER" below.

Header facts used: block_count 41 (40 + 1 MTP block); 30 ssm + 11 attention blocks; expert gate/up IQ3_S in 24 layers and IQ4_XS in 16 layers, expert down Q4_K in all 41; shared expert, attention, ssm, hc tensors Q8_0; output.weight Q6_K; token_embd and per_layer_token_embd IQ4_NL; MTP block (blk.40) all Q4_K; indexer BF16; imatrix dataset `unsloth_calibration_Qwen4-35B-A3B.txt`, 93 chunks; ple.layers [1]; 56.4B params; file_type 15 (Q4_K_M).

| # | Claim | Status | Note or correction | Source |
|---|---|---|---|---|
| 1 | 40 layers (config and card) | confirmed | Header block_count 41 = 40 + MTP block | https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json |
| 2 | Server log says 42 layers | uncited | HEADER: 41. The number 42 appears in neither config nor header. Report's "41 not 42" matches the header | data/mix-31g-header.txt |
| 3 | Qwen3-30B-A3B: 128 experts, 48 layers, ffn 768, top-8 | confirmed | | https://huggingface.co/Qwen/Qwen3-30B-A3B/raw/main/config.json |
| 4 | Mix-31G 21.4 GB (Ollama) vs 20.4 GB (GGUF); Mix-33G 23.6 vs 22.5 | confirmed | Both are GPU memory at 32K context, not file size | https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g |
| 5 | N-gram table 20B/20.5B; 11.5 GB IQ4_NL ~4.5 bit | confirmed | HEADER: 160,003,584 x 128 = 20.48B, x4.5/8 = 11.5 GB | https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF |
| 6 | Total 56B sidebar; 35+20+2 | confirmed | Card text says "about 57B"; header 56.4B | https://huggingface.co/Qwen/Qwen4-35B-A3B |
| 7 | Config table: hidden 2048, 16/2 heads, head_dim 256, 256 experts, top-8, ffn 512, vocab 248,320, ctx 1,048,576, untied, hc 4/256, indexer 2048/4/1, rotary 0.25 | confirmed | Header agrees on all (rope dims 64 = 0.25 x 256) | config.json above |
| 8 | Pattern 10 x (3 DeltaNet + 1 sparse attention); 10 / 30 layers | confirmed | Header: 30 ssm + 10 attention + MTP attention | card above |
| 9 | Linear attn 16 key / 32 value heads, dim 128, conv 4 | confirmed | Header ssm.group 16, rank 32, state 128, conv 4 | config.json |
| 10 | MTP: 1 layer, hybrid, rope_theta 1e7, ~2B | confirmed | Header: nextn block blk.40 | card |
| 11 | N-gram fields (size 3, base 10M, 8 heads, ple_embed_dim 2048, ids [2], "layer 2") | confirmed | Header ple.layers [1] = same layer, 0-based | config.json |
| 12 | Quote: improves quality "without extra compute or accelerator memory" | confirmed | Card words: "without extra compute or accelerator memory overhead" | card |
| 13 | GGUF card: reads only needed rows; `-ot per_layer_token_embd=CPU`; mmap | confirmed | Quote and flag present; mmap advice not separately checked | GGUF card |
| 14 | 3B active (8.6%); KV 20.625 KiB/token | confirmed | Reproduced: 10 layers x 2 x 2 x 256 x 2 B = 20 KiB, plus indexer keys 10 x 256 B / 4 = 0.625 KiB | https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b.md |
| 15 | Vision depth 27, hidden 1152; text-only GGUF | confirmed | | config.json; GGUF card |
| 16 | N-gram rows per token: unknown | confirmed | Sources silent. HEADER hint: ple.head_vocab_sizes has 16 entries of width 128, so likely 16 rows x 72 B per token (inference, not stated) | header |
| 17 | Expert param arithmetic (3,145,728; 805,306,368; 32.2B; 1.007B; 0.126B; 508.6M) | confirmed | All correct | (arithmetic) |
| 18 | Residual 1.6B core; active attention ~1.3B | confirmed | 3B - 1.007 - 0.126 - 0.509 = 1.36B; estimate label fair | (arithmetic) |
| 19 | Log: 364 MiB per layer, 1.42 MiB per expert | uncited | Log not available. HEADER: true only for IQ3_S layers (24 of 40); IQ4_XS layers 416 MiB, MTP block (Q4_K) 432 MiB | header |
| 20 | Routed read 455 MiB/token | wrong | HEADER: 8 x (24 x 1.42 + 16 x 1.625) = 481 MiB | header |
| 21 | Shared expert read ~57 MiB/token | wrong | HEADER: shared is Q8_0, 3.19 MiB/layer, x40 = 127 MiB (the report reused the routed-expert size) | header |
| 22 | Output head 4.5 bit: 286 MB / 273 MiB | wrong | HEADER: Q6_K (6.5625 bit) = 417 MB / 398 MiB. Arithmetic at 4.5 bit was right, the assumption was not | header |
| 23 | Attention/linear residual 1.3B at 4.5 bit = 0.73 GB | wrong | HEADER: Q8_0 (8.5 bit), about 1.39 GB | header |
| 24 | Total ~1.5 GB/token, "matches 3B x 0.5 B" | wrong | Using header types: 0.50 + 0.13 + 0.42 + 1.39 = about 2.4 GB (estimate). The 3B x 0.5 B check assumed uniform 4 bit | header |
| 25 | N-gram row 2048 x 4.5 bit = 1152 B | confirmed | Arithmetic right | (arithmetic) |
| 26 | Build labelled Q4_K_M vs "mixed"; per-tensor types unknown; imatrix data not named | wrong | Label confirmed (file_type 15). Types are known from HEADER (see top). Calibration data is named: unsloth_calibration_Qwen4-35B-A3B.txt, 93 chunks | header |
| 27 | Files 30.88 GB / 33.10 GB | confirmed | | GGUF card |
| 28 | Abliteration removed refusal subspace, method undetailed | confirmed | | GGUF card |
| 29 | KLD 0.117/89.7%/+6.3% and 0.080/91.5%/+3.1%; 80 windows x 2048, assistant tokens only | confirmed | Same on both pages; scored at 2k only | GGUF card; Ollama page |
| 30 | AdvBench 98% to 7%, rule-based classifier, "BF16 only" | confirmed | Numbers and classifier confirmed; "BF16 only" is not stated in the fetched text (inference) | Ollama page |
| 31 | Coding, agentic, long-context, vision not measured; "not a downstream benchmark"; math "clearly degraded" | confirmed | | Ollama page; GGUF card |
| 32 | Qwen 2026/12/07 MTP update quote, no speeds | confirmed | | card |
| 33 | Qwen publishes no acceptance rates | confirmed | None on card | card |
| 34 | orcarouter MTP 83%/92% vs 69%/77%, Mix-33G | confirmed | Greedy decoding; quote on update confirmed | GGUF card |
| 35 | MindStudio 1.35x, 59% acceptance, 3-bit GGUF JSON | confirmed | Repetitive ~3,000-token JSON; short coding prompt only ~4% | https://www.mindstudio.ai/blog/qwen4-35b-a3b-mtp-speedup-gguf |
| 36 | arXiv 2609.35188: median acceptance 74.3% / 62.8%; speedup below accepted length | confirmed | Plain-text windows, A10G GPU, not Qwen4 | https://arxiv.org/html/2609.35188 |
| 37 | arXiv 2609.35481 (TopoEP): all 48 layers; 15.9% / 20.0% hot-set change | confirmed | Model Qwen3-30B-A3B, DAPO-Math and StarCoderData. "15.9% and 20.0%" are the share of top-8 loaded experts changing between adjacent microbatches. "Several times uniform load" not checked | https://arxiv.org/html/2609.35481 |
| 38 | arXiv 2610.23185: "preference-training paper", 10.7x/11.8x, 0.72% | wrong | It is MoEvolve, on-policy distillation with RLVR, not preference training. Numbers are real: "from 11.8x to 10.7x", dead slots 0.44% to 0.72%. Four models studied, Qwen3-30B-A3B the focus | https://arxiv.org/html/2610.23185 |
| 39 | arXiv 2608.07964: strong cross-layer expert affinity for Qwen3-30B-A3B | not in source | Paper is EasyBalance; it reports workload skew, not affinity. Affinity appears only in related work (Lina's observation) | https://arxiv.org/html/2608.07964 |

Labels: "estimate" is used correctly for section 2 arithmetic, but rows 20 to 24 rest on assumed bit widths that the header contradicts, so they should be redone. The "publisher's own, not independently checked" note on quality numbers is accurate. The "Headline discrepancies" 1 to 5 all hold; discrepancy 1 is resolved by the header (41 blocks).
