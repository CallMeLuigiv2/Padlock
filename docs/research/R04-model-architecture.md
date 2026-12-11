> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R04-check.md`. Where the check disagrees with this text, the check wins.

# R04: Qwen4-35B-A3B architecture and the mix-31g build

Scope: web sources only. No weights downloaded, nothing installed or run. Every number cites a URL. Where a source is missing a value it is marked "unknown".

## Headline discrepancies (read first)

1. **Layer count.** The official config and the model card say 40 layers ([config](https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json), [card](https://huggingface.co/Qwen/Qwen4-35B-A3B)). Our server log says 42. The MTP head is one extra layer, which would make 41, not 42. The source of the 42 is unknown. Check the GGUF `block_count` metadata before any memory plan depends on it.
2. **Router experts in Qwen3-30B-A3B.** The question assumed 256. The official config says `num_experts: 128`, `num_hidden_layers: 48`, `moe_intermediate_size: 768` ([Qwen3-30B-A3B config](https://huggingface.co/Qwen/Qwen3-30B-A3B/raw/main/config.json)). 256 is the Qwen4 figure only.
3. **Memory figures for mix-31g differ by source.** Ollama lists 21.4 GB at 32K context ([Ollama page](https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g)). The GGUF card lists 20.4 GB for the same build ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). The GGUF card also gives Mix-33G as 22.5 GB, where Ollama gives 23.6 GB.
4. **N-gram table size.** Sources say 20B, 20.5B, and "20B n-gram embeddings" ([card](https://huggingface.co/Qwen/Qwen4-35B-A3B), [GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). The file size is 11.5 GB at IQ4_NL, which fits 20.5B params at about 4.5 bits.
5. **Total size.** The Hugging Face sidebar shows 56B params ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). The text gives 35B core + 20B n-gram + 2B MTP ([card](https://huggingface.co/Qwen/Qwen4-35B-A3B)).

## 1. Official architecture (Qwen4-35B-A3B)

Config values are from [config.json](https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json) (architecture `Qwen4MoeForConditionalGeneration`, model_type `qwen4_moe`) unless marked.

| Item | Value | Source |
|---|---|---|
| Hidden size | 2048 | config `text_config.hidden_size` |
| Layers | 40 | config `num_hidden_layers` |
| Layer pattern | 10 x (3 x Gated DeltaNet block, then 1 x Qwen Sparse Attention block); every 4th layer is full attention (`full_attention_interval: 4`) | config `layer_types`; [card](https://huggingface.co/Qwen/Qwen4-35B-A3B) "10 x (3 x (Gated DeltaNet -> MoE) -> 1 x (Qwen Sparse Attention -> MoE))" |
| Full-attention layers | 10 | config (derived from pattern) |
| Linear-attention layers | 30 (Gated DeltaNet) | config |
| Attention heads / KV heads | 16 / 2, head_dim 256 | config; [Raschka gallery](https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b.md) "QSA uses 16 query heads and 2 KV heads" |
| Linear-attn heads | 16 key / 32 value, dim 128 each, conv kernel 4 | config `linear_*` fields |
| Routed experts | 256 per layer | config `num_experts`; card |
| Active routed experts | 8 per token | config `num_experts_per_tok` |
| Shared experts | 1 per token | card "8 Routed + 1 Shared"; Raschka |
| Expert FFN size | 512 (routed and shared) | config `moe_intermediate_size`, `shared_expert_intermediate_size` |
| Vocabulary | 248,320 (padded) | config `vocab_size`; card |
| Context length | 1,048,576 native | config `max_position_embeddings`; card |
| Embedding / output head | Untied (`tie_word_embeddings: false`) | config |
| MTP head | 1 layer, hybrid, one full-attention sublayer, `rope_theta` 10,000,000 | config `mtp_num_hidden_layers: 1`, `mtp` block; card "MTP: 1 layer, trained with multi-steps" |
| MTP size | 2B params (card) | [card](https://huggingface.co/Qwen/Qwen4-35B-A3B) |
| N-gram table | `ngram_size` 3, `ngram_vocab_size_base` 10,000,000, `heads_per_ngram` 8, `ple_embed_dim` 2048, `ple_layer_ids: [2]` | config; card "N-gram Embedding: 10,000,000 (bigrams/trigrams at layer 2)" |
| N-gram table parameters | 20.5B (GGUF card "20.5B n-gram lookup table"), see discrepancy 4 | [GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF) |
| Total params | 35B core + 20B n-gram + 2B MTP (card); HF sidebar 56B | [card](https://huggingface.co/Qwen/Qwen4-35B-A3B) |
| Active params | 3B per token (8.6%) | [Raschka gallery](https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b.md) |
| KV cache per token (bf16) | 20.625 KiB | Raschka gallery |
| Vision | depth 27, hidden 1152 (config `vision_config`); not in the text-only GGUF | config; [GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF) "text-only builds" |
| Other config fields | 4-way hyper-connections (`hc_count` 4, `hc_lowrank` 256); indexer (`indexer_budget` 2048, `indexer_n_heads` 4, `indexer_kv_heads` 1); `partial_rotary_factor` 0.25 | config |

**N-gram / PLE table, what it is.** It is a hashed n-gram embedding table added at layer 2 (`ple_layer_ids: [2]`). The card says it "improves model quality without extra compute or accelerator memory" ([card](https://huggingface.co/Qwen/Qwen4-35B-A3B)). Per token, only the rows for that token's n-gram are read. The GGUF card says it "reads only the rows each token needs" and recommends `-ot per_layer_token_embd=CPU` and mmap ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). The number of rows read per token is not stated; it depends on `heads_per_ngram` and `ngram_size`. Treat it as **unknown**.

## 2. Bytes read per token (estimate)

All values below are **estimates** from config numbers. Per-tensor bit widths are not published, so I assume the bit widths in the list below.

Parameter counts from config (exact arithmetic):
- One routed expert: 3 x 2048 x 512 = 3,145,728 params.
- All routed experts: 256 x 3,145,728 = 805,306,368 per layer; x 40 layers = 32.2B.
- Active routed experts per token: 8 x 3,145,728 = 25,165,824 per layer; x 40 = 1.007B.
- Shared expert: 3,145,728 per layer; x 40 = 0.126B.
- Output head: 248,320 x 2048 = 508.6M (untied, read in full each token).
- Embedding lookup: one 2048-wide row per token (negligible).
- Attention + linear-attention + indexer + hyper-connection params: not published. Residual from the "35B core" figure is about 1.6B (estimate; the derivation is 35B - 33.4B). Active attention share is about 1.3B, from 3B active minus the other active parts (estimate).

Bytes per token, using the build's own measured expert size: the Qwen4 log gives 364 MiB per layer for all 256 experts. That is about 1.42 MiB per expert (estimate, from the log).
- Routed experts: 8 x 40 layers x 1.42 MiB = 455 MiB (estimate).
- Shared expert: about 1.42 MiB x 40 = 57 MiB (estimate).
- Output head at 4.5 bits/weight: 508.6M x 0.5625 B = 286 MB, about 273 MiB (estimate; the real bit width is unknown).
- Attention and linear-attention residual (about 1.3B active) at 4.5 bits: about 0.73 GB (estimate).
- N-gram table: 2048 x 4.5 bits = 1152 bytes per row read. Rows per token: unknown.
- Total read per token in the GPU-resident path: about 1.5 GB (estimate; matches 3B active x 0.5 bytes). The n-gram rows are extra and small.

Where each part lives (planning input, not a published fact): attention, shared expert, and head are read every token. Routed experts are read 8 of 256 per layer, so they are the candidates for RAM or SSD. The n-gram table (11.5 GB) is read sparsely from the file.

## 3. The mix-31g build

Source: [Ollama page](https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g), [GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF), [BF16 repo](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated).

- **Quantization.** Built from the abliterated BF16 with an importance matrix, "mixing llama.cpp types tensor by tensor" ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). The n-gram table is IQ4_NL, 11.5 GB. The Ollama metadata labels the build Q4_K_M ([Ollama page](https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g)), which conflicts with "mixed types". **Per-tensor types for the experts, attention, embedding, and head are unknown.** The importance-matrix calibration data is not named.
- **File.** 30.88 GB (Mix-31G). Mix-33G is 33.10 GB.
- **Abliteration.** A refusal subspace was removed from the BF16 weights before quantization. The method is not detailed ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)).
- **Quality numbers exist.** Scored against the abliterated BF16 with full-vocabulary KL divergence, over 80 windows of 2048 tokens, assistant tokens only:
  - Mix-31G: KLD 0.117, top-1 agreement 89.7%, perplexity +6.3%.
  - Mix-33G: KLD 0.080, top-1 91.5%, perplexity +3.1%.
  - Source: [GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF) and [Ollama page](https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g) (same numbers in both).
  - The publisher says these are "not a downstream benchmark" and that long reasoning and math are "clearly degraded" at Mix-31G.
- **Refusal numbers** (AdvBench 98% original to 7% abliterated, and others) were measured on the BF16 only, with a rule-based classifier. Coding, agentic, long-context, and vision were not measured ([Ollama page](https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g)).
- **Memory.** 21.4 GB at 32K context per Ollama, 20.4 GB per the GGUF card (discrepancy 3).

Note: these quality figures are the publisher's own, not independently checked.

## 4. MTP and speculative decoding

- **Qwen's statement.** The model card says: "Update (2026/12/07): The Multi-Token Prediction (MTP) module has been updated to improve generation speed." It gives no speed numbers, and the main weights are unchanged ([card](https://huggingface.co/Qwen/Qwen4-35B-A3B)).
- **Qwen's acceptance rates.** None published. The card has nothing on speculative decoding or acceptance rate.
- **Publisher's numbers (not Qwen).** orcarouter says the MTP head "now follows Qwen's 2026-12-07 MTP update, with the same refusal edit applied." On Mix-33G, drafted-token acceptance is 83% (coding) and 92% (math), up from 69% and 77% with the original head ([GGUF card](https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF)). Unverified.
- **Third-party.** One blog reports a 1.35x speedup and 59% acceptance on a 3-bit GGUF JSON task. The page has promotional text, so treat it as anecdotal ([MindStudio](https://www.mindstudio.ai/blog/qwen4-35b-a3b-mtp-speedup-gguf)).
- **General MTP pattern.** A performance study found median acceptance of 74.3% at draft position 1 and 62.8% at position 2 on plain text, and speedup stays below mean accepted length ([arXiv 2609.35188](https://arxiv.org/pdf/2609.35188)). That is not Qwen4 data.

## 5. Router expert balance

- **Qwen4.** No published routing or balance statistics. The card lists expert counts only ([card](https://huggingface.co/Qwen/Qwen4-35B-A3B)).
- **Qwen3-30B-A3B.** 128 experts, top-8, 48 layers ([config](https://huggingface.co/Qwen/Qwen3-30B-A3B/raw/main/config.json)). Not 256 (discrepancy 2).
- **Papers (model identity not always confirmed from snippets):**
  - TopoEP profiled all 48 layers on math and code data. A small set of experts gets several times the uniform load, and the hot set changes between batches (15.9% and 20.0% of the top-8 change) ([arXiv 2609.35481](https://arxiv.org/pdf/2609.35481)).
  - A preference-training paper reports the hottest expert slot at 10.7x the uniform reference after training (11.8x before), with about 0.72% of slots never selected ([arXiv 2610.23185](https://arxiv.org/pdf/2610.23185)).
  - A cross-layer study reports strong cross-layer expert affinity for Qwen3-30B-A3B ([arXiv 2608.07964](https://arxiv.org/pdf/2608.07964)).
- **Implication (estimate).** Routing is skewed and task-dependent, so the 8-of-256 average is not the hit rate for a given expert. Cache sizing for experts in GPU or RAM needs a measured trace from this model, not a uniform assumption.

## Open items

- Confirm the layer count (40 vs 42) from the GGUF metadata.
- Get per-tensor quant types from the GGUF tensor list (not from the card).
- Get Qwen's MTP update notes or a vLLM/llama.cpp thread with measured acceptance.
- Measure expert hit rates on our own prompts.

## Sources

- https://huggingface.co/Qwen/Qwen4-35B-A3B
- https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json
- https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b.md
- https://ollama.com/orcarouter/Qwen4-35B-A3B-abliterated:mix-31g
- https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated-GGUF
- https://huggingface.co/orcarouter/Qwen4-35B-A3B-abliterated
- https://huggingface.co/Qwen/Qwen3-30B-A3B/raw/main/config.json
- https://www.mindstudio.ai/blog/qwen4-35b-a3b-mtp-speedup-gguf
- https://arxiv.org/pdf/2609.35188
- https://arxiv.org/pdf/2609.35481
- https://arxiv.org/pdf/2610.23185
- https://arxiv.org/pdf/2608.07964
