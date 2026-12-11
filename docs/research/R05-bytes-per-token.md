> Engineering note, 2026-12-11. Computed from the model file's own header, not from the web. Not yet checked by a second model.
>
> The R04 check estimates about 2.4 GB per token. This note says 2.8 GB (2,324 + 481 MiB). The difference is the gated residual weights (`hc_*`, about 342 MiB, Q8_0) and the routers (80 MiB). Both are read for every token, and the check left them out.

# R05. What one token reads, from the model file itself

**Source.** `ollama show orcarouter/Qwen4-35B-A3B-abliterated:mix-31g --verbose`,
saved as `data/mix-31g-header.txt`. It lists every tensor with its storage type
and shape. This reads the file's header only and does not load the model.
Bytes per weight come from ggml's block sizes. For example, Q8_0 is 8.5 bits per
weight, Q4_K 4.5, IQ4_XS 4.25 and IQ3_S 3.4375.

## What the file holds

| Part | Weights | Size | Stored as |
|---|---|---|---|
| Routed experts (40 layers x 256) | 32.2 B | 15,392 MiB | Q4_K (down), IQ3_S or IQ4_XS (gate, up) |
| N-gram table (`per_layer_token_embd`) | 20.5 B | 10,987 MiB | IQ4_NL |
| Attention and DeltaNet layers, norms | 1.64 B | 1,674 MiB | mostly Q8_0 |
| Draft layer (MTP, `blk.40`) | 0.86 B | 464 MiB | Q4_K |
| Output head | 0.51 B | 402 MiB | Q6_K |
| Token embedding | 0.51 B | 273 MiB | IQ4_NL |
| Shared expert (40 layers) | 0.13 B | 128 MiB | Q8_0 |
| Routers (40 layers) | 0.02 B | 80 MiB | F32 |
| N-gram layer weights (layer 1) | 0.02 B | 40 MiB | F16, BF16 |
| **Total** | **56.4 B** | **29,440 MiB** | |

Three facts settled by the header:

- **40 real layers.** `block_count` is 41: 40 layers plus the draft layer. The
  "42" in the server log is most likely the output layer counted as one more.
- **The routed experts take 364 MiB per layer in some layers and 416 MiB in
  others.** The gate and up weights are IQ3_S in some layers and IQ4_XS in
  others.
- **The attention and DeltaNet weights are stored at 8 bits (Q8_0).** They are
  read in full for every token.

## What one token reads (no drafting)

| Part | Per token | Where it is today |
|---|---|---|
| Attention / DeltaNet, shared experts, routers, n-gram layer weights, output head | 2,324 MiB, read in full | GPU |
| Routed experts: 8 of 256 in each of the 40 layers | 481 MiB in total, about 12 MiB per layer | experts of about 19 layers on the GPU, the rest in RAM |
| N-gram table | a few rows, about 1 KB | memory-mapped from the SSD |
| Token embedding | one row | |

## First speed ceiling (estimate, to be replaced by E15)

With the placement measured in E01 (experts of about 19 layers on the GPU):

- GPU reads about 2,324 + 19 x 12 = about 2,550 MiB per token. At the
  504 GB/s spec, that is about 5.3 ms.
- CPU reads about 21 x 12 = about 255 MiB per token. At about 55 GB/s (an
  AIDA64 figure for a 5900X, R01, not yet checked), that is about 4.9 ms.
- **One after the other:** about 10.2 ms per token, about 98 tok/s.
- **Fully side by side:** about 5.3 ms, about 190 tok/s.

Both are bandwidth-only ceilings. They assume every kernel runs at full memory
speed and nothing waits. Today the engine writes about 44 tok/s, and that is
WITH drafting. The gap between 44 and these ceilings is what E15b
must explain.

**What this changes:** the GPU's share is not small. The always-read weights
(2.3 GB) take about as long as the CPU's experts. Moving experts onto the card
saves CPU time but adds GPU time, so the best placement is a balance between
the two. That balance is the arithmetic the placement proposal must do.
