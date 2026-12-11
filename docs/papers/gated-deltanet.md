# Gated DeltaNet: Improving Mamba2 with Delta Rule

> Note written by claude-haiku-5-5 on 2026-12-11 from the full HTML (https://arxiv.org/html/2412.06464), read through a summarizing fetch, not verbatim. The fetch covered the paper up to its references. This note covers decoding cost only; training is out of scope here.
> Status: checked by Sonnet on 2026-12-11 against the paper's raw text. Where `gated-deltanet-check.md` disagrees with this note, the check wins.

## Citation
Songlin Yang, Jan Kautz, Ali Hatamizadeh, "Gated Delta Networks: Improving Mamba2 with Delta Rule", arXiv:2412.06464 (submitted 9 Dec 2024, v3 6 Mar 2025, cs.CL and cs.LG). Listed as ICLR 2025 (proceedings link). Links: abstract https://arxiv.org/abs/2412.06464, full text https://arxiv.org/html/2412.06464, code https://github.com/NVlabs/GatedDeltaNet (licence not checked).

## The problem, in one paragraph
Linear attention keeps a fixed-size state instead of a growing KV cache. Mamba2 decays the whole state with one gate; the delta rule replaces one key-value association at a time but has no fast erase. Gated DeltaNet combines both: a data-dependent gate that can clear memory (gate 0) and a delta update that overwrites specific content (Section 1, Section 3.1).

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | 1x H100 (training throughput, Fig. 3) | RTX 4070, 12 GB |
| CPU, RAM | not stated | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | 1.3B-class models; hybrids with sliding window attention (2K window) | Qwen4-35B-A3B: 30 Gated DeltaNet layers + 10 full attention |
| Batch | not stated for decoding | 1 |
| OS, engine | not stated | Windows, llama.cpp |

## How it works
1. **Recurrence (Section 3.1, Eq. 10; Table 1).** S_t = S_{t-1} (alpha_t (I - beta_t k_t k_t^T)) + beta_t v_t k_t^T. alpha_t in (0,1) is the data-dependent gate; beta_t is the writing strength. Read as SGD, alpha_t is an adaptive weight decay (Section 3.1).
2. **State shape (Section 2.1).** Per head, S_t is d_v x d_k. The state is fixed in size (Section 3.2, Section 3.4).
3. **Training form (Section 3.3).** A chunkwise algorithm with chunk size C, matmul-based and tensor-core friendly. Section 2.1 notes that neither the recurrent nor the parallel form is ideal for training.
4. **Hybrids (Section 3.4, Fig. 1).** H1 = Gated DeltaNet + sliding window attention; H2 = Mamba2 + Gated DeltaNet + SWA. SWA window 2K (Section 4).

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|
| Training throughput, 1.3B models, seq x batch 2K x 16 to 16K x 2 | Mamba2 2-3K tokens/s slower than (Gated) DeltaNet | Mamba2 | 1x H100 | Fig. 3 |
| Decoding throughput | not stated | | | |
| Decoding memory per token | not stated (Section 1 says linear attention "substantially reduc[es] memory", no figures) | | | Section 1 |

No decoding numbers and no per-layer state size or head count appear in the text we read.

## Lossless?
Not applicable. This is an architecture: the model is trained with it, so the weights differ from a softmax-attention model. For us the weights are fixed (the Qwen4 file), so the paper's architecture cannot change our output. Its numbers say nothing about running an existing model losslessly.

## What transfers to us, and what does not
- **Fixed-size state, per layer.** The decode-time cost of a DeltaNet layer is reading and writing S_t (d_v x d_k per head) every token, not reading a KV cache that grows with context. The paper says the state is fixed (Section 3.2) but gives no total. For Qwen4 the head count and dims must come from the model header (R05); the paper does not state them.
- **Bytes per token, formula we can use.** State bytes per DeltaNet layer = heads x d_k x d_v x bytes per element. A token reads and writes it once: traffic = 2 x state bytes per layer. Total over 30 layers = 60 x per-layer state bytes. Not computed here because the dims are not in the paper or our notes.
- **Gate and delta terms.** The per-token update is a rank-1 correction plus a decay. At batch 1 this is a small matrix-vector update, memory-bound, like the rest of decode.
- **Training-side chunkwise algorithm.** Does not apply to decoding. Out of scope.

## Idea candidates
1. **Layer L2 (model) and L7 (inference loop): count DeltaNet state traffic in the probe's byte budget.** Mechanism: the probe reads the state size from the model header and adds 2 x state bytes x 30 layers to the per-token bytes it uses for the speed ceiling. Build: a field in the header reader (W6). Expected effect: a correct ceiling. Arithmetic: total = 2.3 GB always-used (given, includes these layers if the state lives on the GPU) + 2 x 30 x (state bytes). Unknown until the header gives heads and dims.
2. **Layer L3 (placement): keep DeltaNet state and the 10 attention layers' KV on the GPU, and offload only experts.** Mechanism: state is small and read every token, so it belongs in VRAM. Build: placement rule in the engine. Expected effect: unknown, since state size is not stated; the rule matters only if state is large relative to the 2.3 GB always-used weights.

## Open questions
- Heads and d_k, d_v for the 1.3B and larger configs are not in the fetched text. The Qwen4 numbers must come from its own header.
- No decoding throughput or latency numbers. Any speed figure for DeltaNet decoding has to come from our own measurement or a different source.
- Read the unread references portion only if a citation is needed.
