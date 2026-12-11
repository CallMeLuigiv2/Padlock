# R08 fact-check

Checked 2026-12-11 by a separate model, read-only. Verdict: of 38 claims checked, **22 confirmed, 5 wrong or materially misleading, 5 not in source, 4 unreachable, 1 does not exist, 1 uncited** (counts are of the table rows below). The Qwen3 router section and the PR #29887 numbers are accurate. The biggest errors are (a) the report says no Qwen4 router code was found, but `qwen4_moe` and `qwen3_5_moe` are on transformers main and the Qwen4 config is on the Hub; (b) the report says #29887's policy is LRU and implies #30966's CPU-side misses may be random, but by the #30966 merge the policy is a frequency-aware ClassLRU and the CPU gets the lowest-frequency misses; (c) three "lossless" labels are wrong or unsupported (AdapMoE, Pre-gated MoE, ProMoE); (d) two paper figures are mis-attributed (Pre-gated "cannot be interrupted", MoE-Spec at tree 127). Line numbers are for transformers main fetched 2026-12-11 and llama.cpp commits named below.

## Claim table

| Claim | Status | Note or correction | Source |
|---|---|---|---|
| Qwen3 gate is bare `nn.Parameter` (num_experts, hidden), `F.linear`, no bias | confirmed | `modeling_qwen3_moe.py` L257 (param), L261 (F.linear) | https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/qwen3_moe/modeling_qwen3_moe.py |
| Softmax over all experts in float, before top-k | confirmed | L262 softmax(dtype=float32), L263 `torch.topk` | same |
| Renorm only if `norm_topk_prob` | confirmed | L264-265 | same |
| Weights cast to logits dtype; experts accumulate with `index_add_` | confirmed | cast L266; `index_add_` L245 (in the experts class, not the router) | same |
| No shared expert, no router bias in Qwen3 file | confirmed | no `shared_expert` string in the file; block is L271-282 | same |
| Load-balancing loss exists, training only | confirmed | L647-649 uses it only when aux loss is requested (not re-read in depth) | same |
| `norm_topk_prob` default False; `num_experts_per_tok` default 8 | confirmed | `configuration_qwen3_moe.py` L96, L98 | https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/qwen3_moe/configuration_qwen3_moe.py |
| Qwen3MoeModel docstring says "post-softmax" logits | not in source | not rechecked; the code returns pre-softmax logits (L261, L268), so the report's conclusion holds if the docstring says that | HF docs page |
| "No Qwen4 router code found" | wrong | `models/qwen4_moe/` exists on main. `Qwen4MoeTextTopKRouter` `modeling_qwen4_moe.py` L703-720: same softmax-then-topk-then-optional-renorm as Qwen3 (L715-719). Shared expert is `Qwen4MoeTextMLP` with a `Linear(hidden,1)` gate, `sigmoid(gate)*shared_out` added to routed output (L729-741). Qwen3.5 MoE has the same pattern (`modeling_qwen3_5_moe.py` L983, L997, L1006). | https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/qwen4_moe/modeling_qwen4_moe.py |
| Qwen4-35B-A3B: 8 of 256 routed + 1 shared, 40 layers | confirmed | Hub `config.json`: `num_experts` 256, `num_experts_per_tok` 8, `num_hidden_layers` 40, `shared_expert_intermediate_size` 512, `mtp_num_hidden_layers` 1. Note: the config class default in transformers (512 experts, top-10) is NOT this model. | https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json |
| Qwen4 renormalises top-k? (report: not found) | wrong (gap filled) | `norm_topk_prob` class default is **True** (`configuration_qwen4_moe.py` L164) and the Hub config does not override it, so Qwen4 renormalises, unlike Qwen3. Confirm against the GGUF metadata. | config files above |
| Qwen4 MTP exists | confirmed | 1 MTP layer in config; the 22% M5 speed-up from one outlet stays unverified | Hub config |
| Sebastian Raschka gallery page | unreachable | not opened; not needed now that the config is read | n/a |
| llama.cpp router code in `src/` "not found" | uncited | `llama-graph.cpp` L2523-2525 names the tensors `ffn_moe_argsort` and `ffn_moe_topk` (see logging row) | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/src/llama-graph.cpp |
| Pre-gated MoE: 23% overhead vs GPU-only | confirmed | It is in the introduction, not the abstract. The report's "abstract" wording is slightly off. | https://ar5iv.labs.arxiv.org/html/2308.12066 |
| Pre-gated: copy "cannot be interrupted" with cudaMemcpy | not in source | phrase and cudaMemcpy not found in the HTML text | same |
| Pre-gated: lossless? (report: no identity claim) | wrong in spirit | not lossless: it changes the architecture and the pre-gate must be trained during fine-tuning. Quality is "comparable" with small drops (e.g. Base-128 CB Web QA EM 27.4 to 25.8). The report should say "not lossless, needs fine-tuning". | same |
| HOBBIT top-1 next-layer 96% (Mixtral), 2-3 layers ahead ~90% | confirmed | | https://arxiv.org/html/2411.01433v2 |
| HOBBIT p in 1 to 3 | confirmed | | same |
| HOBBIT not lossless; drop at most 1% | confirmed | wording: "no more than 1% across both tested datasets for all evaluated models"; low-precision substitution and expert skipping (T2) | same |
| ProMoE learned predictor 84.7% (DS-1, QW-2); token-based 58.3%; skip-based QW-2 66.9%; stride -5% | confirmed | | https://arxiv.org/html/2410.22134v3 |
| ProMoE per-layer LRU cache | confirmed | | same |
| ProMoE 2.21x prefill, 1.31x decode "vs LRU" | wrong context | those are vs an LRU cache baseline (up to 2.48x / 1.46x); the abstract headline (2.20x / 2.07x) is vs offloading systems. The report says "vs LRU" for decode only; fine, but it should name both. | same |
| ProMoE equivalent to the original model | confirmed as an authors' claim | "performs computations that are equivalent to the original model"; they contrast with Pre-gated and SwapMoE. No separate output-equality test. Label: lossless by design, unmeasured. | same |
| AdapMoE: 25% fewer activated experts, 1.35x, no accuracy loss | confirmed (numbers) | abstract: "without accuracy degradation" | https://arxiv.org/abs/2408.10284 |
| AdapMoE lossless label ("authors claim no accuracy loss") | wrong | it is lossy by construction: adaptive gating skips experts, which changes the computation. Not lossless. "Contested by HOBBIT" is uncited. | same |
| MoE-Infinity: sequence-level activation tracing | confirmed (abstract only) | arXiv 2401.14361 v3 title now "MoE-Infinity: Efficient MoE Inference on Personal Machines with Sparsity-Aware Expert Cache"; claims 3.1-16.7x lower per-token latency vs vLLM, Ollama, DeepSpeed, BrainStorm. Lossless status not stated in the abstract. The report's "not verified" URL slot can be filled. | https://arxiv.org/abs/2401.14361 |
| FATE: previous layer's gate input to prefetch | confirmed | adds shallow-layer-favouring cache and quantization, so not shown lossless; reports about 99% expert hit rate | https://arxiv.org/abs/2502.12224 |
| PROBE ~90% next-layer accuracy | confirmed | Sec 6.4: 87-94% across layers. Dispatch follows ground-truth router (Sec 4.2), so it is lossless by design; the report left this "not found". | https://arxiv.org/html/2602.00509v2 |
| SeqMoE LRU 60.02-88.50%, best 84.56-96.97% | not in source | abstract gives only 96.97% hit rate at 45% residency; the LRU figures were not visible (PDF unreadable) | https://arxiv.org/abs/2609.12978 |
| 2511.05814: LFU strong gains over LRU | confirmed (no numbers) | abstract: "strong improvements from LRU"; no figures given | https://arxiv.org/abs/2511.05814v1 |
| fMoE: LFU beats LRU, its method beats both | not in source | abstract (FineMoE, 2502.05370): 47% lower latency, 39% higher hit rate vs unnamed baselines; no LFU/LRU statement | https://arxiv.org/abs/2502.05370 |
| MaskCoFT: LFU highest hit rate on DeepSeek-V2-Lite and Mixtral | not in source | abstract mentions fetches per token (-23.7% Mixtral, -10.1% DeepSeek-V2-Lite) and joint fine-tuning; no LFU claim | https://arxiv.org/abs/2609.34077 |
| DALI: LRU and score-based policies poor on those two models | not in source | abstract says only that existing policies "neglect workload dynamics" | https://arxiv.org/abs/2602.03495 |
| MoE-Spec OLMoE tree 31: 29 vs 39 distinct experts, budget 32 | confirmed | | https://arxiv.org/html/2602.16052v1 |
| EAGLE-3 touches 54 of 64 at tree 127 | wrong or inconsistent | intro says 127; Sec 4.3 gives 54 at tree size 255. The paper contradicts itself; cite with care. "MoE-Spec saturates at 32" holds. Qwen3 expert counts: confirmed not reported (it reports speed and quality only). MoE-Spec is lossy (truncation/substitution), which the report did not say. | same |
| Utility-driven SD: 3 draft tokens up to 6 experts, "3x data movement" | confirmed | Sec 1 | https://arxiv.org/html/2506.20675v1 |
| K=7, "over seven unique activations", abstract 2-3x | confirmed | the paper calls that a 3.5x increase (Sec 2.4); the abstract says 2-3x | same |
| MoESD formula N(1-q^n), q=1-m/N | unreachable | formula not on the abstract page; it is the standard uniform-independent result and mathematically correct, but not confirmed in the paper | https://arxiv.org/abs/2505.19645 |
| 2610.34440: verification cost not affine in k | confirmed (inferred) | abstract: deduplicating engine wins only at about 5-8 tokens per pass or never | https://arxiv.org/abs/2610.34440 |
| #29887: merged 2026-10-07, author am17an, title | confirmed | `gh pr view`: mergedAt 2026-10-07T18:07:46Z, merge commit d6cf9acb | https://github.com/ggml-org/llama.cpp/pull/29887 |
| "Merged by ggerganov" | not in source | merger not in the data I pulled | same |
| #29887 hit rates 77% (4090, 11000 MiB), 89% (5090, 19000 MiB) | confirmed | table in PR body; also 72% and 77% for `--fit` rows | same |
| #29887 batches of 32 or fewer; separate banks per layout | confirmed | PR body | same |
| #29887 policy is LRU | confirmed for that commit, misleading now | see code section: pure LRU at d6cf9ac, ClassLRU/CRF from #30966 on | code section |
| Fork "plain LRU performs very poorly" | unreachable | comment thread not re-read | n/a |
| #30966 merged 2026-11-07; adds `--moe-cache-cpu-share` and tune script | confirmed | mergedAt 2026-11-07T16:20:59Z; title "run missed experts on CPU, add tuning script"; merge commit e95426f1 | https://github.com/ggml-org/llama.cpp/pull/30966 |
| #30966 file list and `cpu_parts` | wrong in part | files confirmed (`llama-moe-cache.cpp`, `llama-graph.cpp`, `arg.cpp`, plus `ggml-backend.cpp`, `docs/moe-cache.md`); no symbol `cpu_parts` in the file, the names are `plan(...)`, `get_cpu_map`, `cpu_map`, `n_cpu` | same |
| Reviewer question on random vs usage-based CPU misses: unanswered | wrong to leave open | the code answers it: lowest CRF misses go to the CPU, not random | code section |
| Logging: eval callback sets `cb_eval = common_debug_cb_eval` | confirmed | `examples/eval-callback/eval-callback.cpp` L56-57 | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/examples/eval-callback/eval-callback.cpp |
| Filters are anchored regexes on `t->name`; empty list matches all | confirmed | `common/debug.cpp` L24-26 (anchor `^`), L150-160 | https://raw.githubusercontent.com/ggml-org/llama.cpp/master/common/debug.cpp |
| Router top-k tensor name not verified | does not exist as "not found" | the name is `ffn_moe_topk` (`src/llama-graph.cpp` L2525, plus `ffn_moe_argsort` L2523), so a filter `ffn_moe_topk` works (per-layer suffix `-<il>`) | llama-graph.cpp link above |
| `LLAMA_MOE_CACHE_TRACE` hook, format not read | confirmed, now read | env var read at `llama-moe-cache.cpp` L494; binary file with magic `MCT1`, header L646-668; each record = int32 layer, n_used, n_ids then the expert ids (L674-678). It logs the ids of each lookup. This is the cheapest router logger when `--moe-cache-mib` is on. | e95426f1 code |

## llama.cpp cache policy, from the code

Read `src/llama-moe-cache.cpp` at two commits: d6cf9acb (merge of #29887, 2026-10-07) and e95426f1 (merge of #30966, 2026-11-07). The file has since changed (#33963 on 2026-12-09 moved lookup and fill into the graph), so re-read master before citing line numbers.

**At #29887 (d6cf9acb), pure LRU.** `moe_cache_lru` at L15-119: one doubly linked list over all slots of a layout group. `plan()` L74-119 dedupes the selected ids, moves hits to the tail (`touch`, L97-101), then for each miss in sorted expert order evicts the head (L109-115) and records a fill. Every miss is uploaded; nothing is admission-controlled. Experts selected by the current call are protected because hits are moved to the tail first.

**At #30966 (e95426f1), ClassLRU with CRF.**
- Policy: L20-24. CRF is "combined recency and frequency", uses decayed with a half-life of 128 tokens (`crf_half_life` L27-28), and it is retained across evictions. `class = floor(log2(CRF))`, capped at 7 (`class_of` L115-117, `n_class = 8`).
- Per use: `use()` L125-128 does `crf = decayed_crf + 1`; hits are re-filed in the list of their class (L215-217).
- Eviction: `victim()` L152-175 takes an empty slot first; otherwise the least-recently-used unselected slot of each class list, and picks the one with the largest `age / 2^class` (L164-165). Frequent experts therefore age more slowly. Experts chosen in the current `plan()` are never evicted (`is_selected` L131-139).
- Misses: after hits, in `plan()` L223-266, the number given to the CPU is `n_cpu(n_misses)`, a carried integer share of `--moe-cache-cpu-share` (L803-811; fraction stored in 1/65536 with carry `cpu_acc`). The CPU gets the misses with the **lowest CRF** (sort at L228-233, ties by expert id). It is not random. A CPU miss is not cached, and its slot is a zero slot (`n_slots + z`, L261-262); the experts are listed in `cpu_map` (L816-826) and the graph runs them from host memory. A miss that keeps being used gains CRF and so enters the cache later.
- Other misses are uploaded in expert-id order so adjacent experts get adjacent slots and merge into one copy (L268-283).
- The share applies only once the cache is full (`g.lru.n_filled == g.lru.n_slots`, L807). Before that every miss is uploaded (docs/moe-cache.md says the same).
- Cache is used only for small batches (comment near L693: large batches would evict generation experts).
- Failure case: `plan()` returns false and the code aborts if one batch selects more distinct experts than there are slots (L205-207, L814-816). Relevant to speculative decoding with large verify batches.
- Selected ids are read back with `ggml_backend_tensor_get_async` plus a synchronize (L799-800), so every layer pays a GPU-to-host sync per lookup (this was replaced in #33963).

Docs: `docs/moe-cache.md` (added by #30966). Tuner: `scripts/moe-cache-tune.py` runs 6 server runs (two cache sizes times shares 0, 0.5, 0.95), then replays the routing through a copy of the cache logic.
