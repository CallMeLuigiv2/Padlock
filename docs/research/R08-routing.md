> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R08-check.md`. Where the check disagrees with this text, the check wins.

# R08: MoE routing, expert prediction, expert caching, and measurement

Scope: read-only web research. Nothing was downloaded, installed or run. Code claims about transformers were read through a fetch-and-summarise tool on the live `main` branch, so exact lines must be re-checked against a pinned commit before any paper cites them. Items marked **not found** were not located in the sources I could reach.

## 1. Router mechanics

**Qwen3 MoE (transformers, current main).** The router is `Qwen3MoeTopKRouter` inside `Qwen3MoeSparseMoeBlock` in `src/transformers/models/qwen3_moe/modeling_qwen3_moe.py`. Per the fetched source:
- The gate is a bare `nn.Parameter` of shape `(num_experts, hidden_dim)` with no bias, used as `F.linear(hidden_states, self.weight)`. Source: https://raw.githubusercontent.com/huggingface/transformers/main/src/transformers/models/qwen3_moe/modeling_qwen3_moe.py
- Softmax runs over all experts first, in float: `softmax(router_logits, dtype=torch.float, dim=-1)`. So softmax is **before** top-k.
- `torch.topk(router_probs, self.top_k, dim=-1)` selects the experts.
- Renormalisation is conditional on `norm_topk_prob`: the top-k weights are divided by their sum. Same source.
- The top-k weights are cast to the logits' dtype, then each expert output is scaled by its weight and accumulated with `index_add_`. Same source.
- There is no shared expert and no router bias in this file. A load-balancing **loss** (`load_balancing_loss_func`, used in `Qwen3MoeForCausalLM`) exists but is training-only. Same source.

**Config default.** `norm_topk_prob` defaults to `False` in `Qwen3MoeConfig`; the docstring says "Whether to normalize the weights of the routed experts." `num_experts_per_tok` defaults to 8. Source: https://huggingface.co/docs/transformers/model_doc/qwen3_moe

**Docstring inconsistency.** The `Qwen3MoeModel` docstring calls `router_logits` "Raw router logits (post-softmax)", which contradicts the code's logits-then-softmax order. Trust the code, not that docstring. Same HF docs page.

**Qwen4-35B-A3B.** No official technical report or router code was found. Secondary sources (not code) say 8 of 256 routed experts per token plus one shared expert, with 40 layers. Sources disagree on active parameters. Sebastian Raschka's gallery: https://sebastianraschka.com/llm-architecture-gallery/models/qwen4-35b-a3b/ . Whether Qwen4's router is softmax-then-top-k with renormalisation, and whether a shared-expert gate exists: **not found**. Read the model's `modeling_*.py` once it is on the Hub, or the GGUF tensor list.

**llama.cpp router code.** Qwen3-MoE and Qwen4 router functions in `src/` were **not found**; I did not fetch those files.

## 2. Predicting the next layer's experts

| Method | Prediction accuracy and lead | Cost of a wrong guess | Lossless? | Source |
|---|---|---|---|---|
| Pre-gated MoE (Hwang et al.) | Abstract only; the next-block accuracy figure was **not found** in the abstract. It changes the gate so layer L's gate picks experts for layer L+1. Reports 23% overhead vs an oracle GPU-only setup. | The paper says a copy in flight "cannot be interrupted" with cudaMemcpy, so a wrong expert must finish loading. No numeric penalty given. | Abstract says "same level of model quality"; no output-identity claim. | https://arxiv.org/abs/2308.12066 |
| HOBBIT | Mixtral-8x7B only: next-layer top-1 accuracy "averaging 96% across layers"; 2-3 layers ahead "around 90% on average". Top-k accuracy **not found**. Predicts up to p layers ahead, recommends p in 1 to 3. | Wrong prefetch blocks on the copy. Substitutes low-precision expert versions on cache miss. | **No**: accuracy "decreases by no more than 1%" after mixed precision (Sec 5.3). | https://arxiv.org/html/2411.01433v2 |
| ProMoE | Learned predictor takes each layer's input: "average accuracy of 84.7%" across DS-1 and QW-2 (Sec 4.3). Token-based predictor 58.3%; skip-based QW-2 66.9%. Stride prefetching drops accuracy about 5%. GoodPred values **not found** in text. | Not quantified in the text I read. | Claims equivalence to the original model (Sec 8); no output-equality test found. | https://arxiv.org/html/2410.22134v3 |
| AdapMoE | Adaptive expert gating; uses next-layer gate functions for prefetch. Reports 25% fewer activated experts and 1.35x speedup "without accuracy loss". Not fetched: the claim is secondary-cited as contested for small top-k. | not found | Authors claim no accuracy loss; contested by HOBBIT's comparison. | https://arxiv.org/abs/2408.10284 |
| MoE-Infinity | Sequence-level activation tracing. Not fetched; no numbers verified. | not found | not found | not verified |
| FATE | Reuses previous layer's gate input to run next layer's gate for prefetch. Not fetched. | not found | not found | https://arxiv.org/abs/2502.12224 |
| PROBE | Lookahead predictor distilled from the target router; next-layer hotspot forecasting, about 90% accuracy per search snippet (not verified). | not found | not found | https://arxiv.org/html/2602.00509v2 |

Note: ProMoE's stride and token-vs-learned numbers are the only accuracy figures I could read in full text. HOBBIT's 96% is top-1 on Mixtral only; do not compare it directly to ProMoE's 84.7%, which pools two other models.

## 3. Cache policies

**Papers and numbers.**
- ProMoE uses a "standard per-layer LRU cache" (Sec 6.1). Its reported gains (2.21x prefill, 1.31x decode vs LRU, Sec 7.2) are latency, not hit rate. Hit-rate figures: **not found** in text. https://arxiv.org/html/2410.22134v3
- SeqMoE (https://arxiv.org/pdf/2609.12978), per search snippet, reports average hit rates across five cache sizes: LRU 60.02% to 88.50%, with the best predictive policy 84.56% to 96.97%. Snippet only; verify the table.
- arXiv 2511.05814 (Mixtral-offloading based) reports LFU giving strong gains over LRU. Snippet only; numbers **not found**. https://arxiv.org/abs/2511.05814v1
- fMoE (https://arxiv.org/pdf/2502.05370) says LFU beats LRU, and its own method beats both. Snippet only.
- MaskCoFT (https://arxiv.org/pdf/2609.34077) trace simulation: LFU has highest hit rate on DeepSeek-V2-Lite and Mixtral-8x7B. The model is fine-tuned, so this is not stock.
- DALI (https://arxiv.org/pdf/2602.03495) says LRU and score-based policies both perform poorly on DeepSeek-V2-Lite and Mixtral-8x7B because they ignore workload.

I found no single head-to-head LRU vs LFU table on both Mixtral and DeepSeek with identical settings. Treat all snippet numbers above as leads.

**llama.cpp `--moe-cache-mib` (PR #29887).** Fetched from https://github.com/ggml-org/llama.cpp/pull/29887:
- Merged 7 October 2026 by ggerganov, opened by am17an. The title is "llama : add a GPU cache for MoE experts kept in host memory".
- Policy: **LRU**. "MUL_MAT_ID ops on host experts run on the GPU with an LRU cache of experts, only the misses are uploaded." No router-score or frequency admission in this PR. A commenter's fork found plain LRU "performs very poorly" and used frequency-based policy; that is a fork, not this PR.
- Applies only to batches of 32 tokens or fewer; larger batches use the normal offload path. Separate banks per layer layout.
- Flag behaviour: `--fit` counts the cache in its budget; `-cmoe` keeps experts on CPU; single device only at merge.
- Author's hit rates (Qwen3.8-Flash-Next Q4_0, decode): RTX 4090 `-cmoe --moe-cache-mib 11000` 77%; RTX 5090 `-cmoe --moe-cache-mib 19000` 89%. Author-reported, not independently reproduced.
- Function names mentioned in the discussion: `MUL_MAT_ID`, `ggml_backend_tensor_set_async`, `common_params_fit_impl`, `build_moe_ffn_exps`, `LLAMA_MOE_HOT`.

**llama.cpp PR #30966** (https://github.com/ggml-org/llama.cpp/pull/30966, merged 7 November 2026 per page): adds `--moe-cache-cpu-share`, which computes a share of cache misses on the CPU instead of uploading them. Adds `scripts/moe-cache-tune.py` for calibration. Files: `src/llama-moe-cache.cpp` (`plan`, `cpu_parts`), `src/llama-graph.cpp` (`moe_cache->get_cpu_map(il)`), `common/arg.cpp`. A reviewer asked whether CPU-side misses could be chosen by usage statistics instead of at random; **the page does not show an answer**. Do not assume the selection is random without reading the code.

## 4. Routing under speculative decoding

- **MoE-Spec** (https://arxiv.org/html/2602.16052v1): OLMoE-1B-7B, draft tree size 31: MoE-Spec averages 29 distinct experts (budget 32), EAGLE-3 averages 39 (of 64). At tree size 127, EAGLE-3 touches 54 of 64. MoE-Spec saturates at its budget of 32. Qwen3-30B-A3B and Mixtral distinct-expert counts vs tree size: **not found**.
- **Utility-Driven Speculative Decoding** (https://arxiv.org/html/2506.20675v1): on Mixtral (top-2), three draft tokens can activate up to 6 experts, "a 3x increase in data movement". For K=7 with eight tokens, "over seven unique expert activations, on average" under uniform routing, with real overhead lower due to expert affinity. Abstract: draft tokens raise data movement and verification time by 2 to 3x.
- **MoESD** (arXiv 2505.19645): expected distinct experts under uniform routing is N(1 - q^n), q = 1 - m/N, as cited by later work (search snippet, not fetched).
- **Speculative Decoding for MoE: Expert Bytes, Kernel Bandwidth and the Best Draft Length** (https://arxiv.org/pdf/2610.34440): argues verification cost is not affine in k. Snippet only.

**MTP draft routing vs main routing.** **Not found.** No paper located that measures whether an MTP head's routing agrees with the main model's routing. The closest is PROBE, which uses a router-derived lookahead predictor, not an MTP draft. Qwen4 MTP details (secondary sources only): a drafter exists for GGUF builds; a 22% speed gain on M5 with three draft tokens is reported by one outlet (unverified).

## 5. Logging router decisions in llama.cpp

- The eval callback is the documented hook. `examples/eval-callback/eval-callback.cpp` sets `params.cb_eval = common_debug_cb_eval` and `params.cb_eval_user_data`, and notes that it runs per graph node through the backend scheduler. https://raw.githubusercontent.com/ggml-org/llama.cpp/master/examples/eval-callback/eval-callback.cpp
- `common/debug.cpp` implements `common_debug_cb_eval` and `common_debug_cb_user_data`. Filters are regex patterns, anchored at the start with `^`, matched against `t->name`. An empty list matches all tensors. There is no op filter. Matched tensors are logged with name, type, op and shapes. Non-quantised matches print the first and last 3 entries per dimension plus a sum. `abort_on_nan` exits. Output is via `LOG`; the code writes no files and reads no environment variables. https://raw.githubusercontent.com/ggml-org/llama.cpp/master/common/debug.cpp
- Implication for us: the router's top-k output tensor name (for example one containing `ffn_moe_topk`) is not confirmed in these files. Find the exact name with `ggml` graph dump or the model source before writing the filter. **Name not verified.**
- A `LLAMA_MOE_CACHE_TRACE` hook is mentioned in PR #30966's discussion (https://github.com/ggml-org/llama.cpp/pull/30966). Its format was not read.
- Custom ops and `GGML_SCHED` debug: **not found** as a documented route in the sources I reached.

## Gaps for a second pass
1. Pin one transformers commit and one llama.cpp commit; re-read `Qwen3MoeTopKRouter` and any Qwen4 router with line numbers.
2. Read ProMoE's Figure 8 and GoodPred definition; read MoE-Infinity's paper directly.
3. Find the Qwen4 technical report or model card for router and MTP details.
4. Measure distinct-expert counts vs k on our own model via eval callback rather than relying on Mixtral numbers.
