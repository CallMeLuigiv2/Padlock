# Idea board: what the papers suggest for our case

From the 23 paper notes of 2026-12-11 (batches A to D), all checked against the
papers' raw text. Every
idea here is **lossless** (same weights, same math, same tokens) or is listed
under "Rejected". Nothing here is measured on our PC yet. Each idea becomes a
proposal in `docs/rfc/` only when the measurement it depends on exists.

## Corrected numbers used below

The notes repeated one slip: "12 MiB per layer" is the 8 active experts
together, not one expert. From the model header (`docs/research/R05`):

| Quantity | Value |
|---|---|
| One expert | 1.42 MiB (24 layers, IQ3_S) or 1.63 MiB (16 layers, IQ4_XS). About 1.5 MiB on average |
| Experts read per layer per token | 8, about 12 MiB |
| Layers whose experts sit in RAM today | about 21 of 40 |
| CPU computing one missed expert | 1.5 MiB at about 55 GB/s is about 0.03 ms (memory time only) |
| Copying one expert to the GPU | 1.5 MiB at about 25 GB/s (pinned, R01: forum figures) is about 0.06 ms, plus a little GPU time |
| Experts in RAM, per token, all on the CPU | 21 x 12 MiB = about 252 MiB, about 4.6 ms |

**At batch 1, computing a missed expert on the CPU is about half the cost of
copying it**, unless it will be used again soon. That is why llama.cpp's
tuning example picks a high CPU share for small caches.

## The fact most ideas hang on: drafting multiplies expert reads

Verifying t positions at once touches the UNION of their experts. If routing
were uniform, a layer with 256 experts and 8 per token would touch (MoESD, Eq. 8,
checked):

| Positions verified (t) | Distinct experts per layer | MiB per layer | CPU time for 21 RAM layers |
|---|---|---|---|
| 1 | 8.0 | 12 | about 4.6 ms |
| 2 | 15.8 | 24 | about 9.0 ms |
| 3 (draft depth 2, today) | 23.3 | 35 | about 13.4 ms |

So under uniform routing a verify pass of 3 costs the CPU almost 3 times a
single token. Drafting pays only if acceptance and real routing overlap beat
that. Real routing is not uniform: tokens close together pick some of the same
experts. **How much they overlap on our model is unknown.** It is the first
thing E16 measures, and the draft-length ideas below depend on it.

## Candidates, by layer

| # | Idea | Layer | From | Depends on | First estimate |
|---|---|---|---|---|---|
| I1 | **Pick the draft length per step** (0, 1 or 2) from measured verify times and acceptance: k* maximises tokens per step over time per step. 0 switches drafting off when it does not pay | L7 | Lan (best draft length), Cascade | E15b (verify times), E16 (overlap, acceptance) | unknown; can only be at least as good as today's fixed 2 |
| I2 | **Prefetch the verify pass's experts from the MTP layer's own routing.** The draft layer picks experts for the drafted tokens before the main model runs | L4, L6 | SP-MoE, Specter | E16: how often the MTP's experts match the main model's. **No paper measures this for an MTP head** (R08 and these notes); a possible research gap | with 90% recall, 2.3 of 23.3 experts per layer still miss; the gain depends on whether copies overlap compute |
| I3 | **Predict layer L+1's experts from layer L** (apply the next gate early) and copy them while layer L runs. A wrong guess only costs bandwidth | L4, L6 | ProMoE, AdapMoE, Pre-gated (lossless part only) | E16 (accuracy on our model), E15b (is the copy path free during compute?) | unknown |
| I4 | **Cache keeps what drafting needs:** count experts touched by draft tokens, and protect experts in use for the whole verify pass | L3 | Specter, MoE-Spec (its importance measure, not its budget) | E17 (hit rate with llama.cpp's cache as it is) | unknown; llama.cpp's policy is already frequency-aware, so expect small |
| I5 | **CPU or copy, decided per layer** from a cost model with the PC's measured constants, instead of one global CPU share | L3, L6 | Fiddler, HeteroMoE, DALI | E15a (real RAM and PCIe speeds), E17 | unknown; HeteroMoE's own ablation: the choice of which misses go where costs 2 to 13% |
| I6 | **CPU and GPU work at the same time** inside a layer, on separate streams, instead of in turns | L6 | MoE-Lightning, the collaborative-cache paper, SpecMoEOff | E15b (how much time is waiting) | ceiling from R05: 98 tok/s in turns, 190 side by side (bandwidth only) |
| I7 | **Fit the constants per PC** (bandwidths, time per expert, verify time per position) in a short probe run, and drive I1, I5 and the cache size from them | L1, W6 | HeteroMoE (fits its constants), Lan (bandwidth fit), llama.cpp's moe-cache-tune | the probe (W6) | makes every other idea right on each PC instead of on spec sheets |
| I9 | **Draft from the context, with no extra model**: copy a continuation from earlier in the conversation or from the project's files when the text repeats (code edits, quotes). Verified like any draft, so lossless in exact arithmetic | L7 | REST, Lookahead decoding | E16-style trace on real coding sessions: how often a context draft is accepted | REST reports 1.7x to 2.4x on dense models; for us the verify cost is the expert union above, so unknown |
| I10 | **A roofline per PC** as the probe's first output: bytes per token per part (R05) over each memory's measured speed gives the ceiling, and the gap to the measured speed says where to look | L1, W6 | the roofline study, MoE-Lightning's hierarchical roofline | E15a | the method, not a speedup |
| I8 | **Small layer-distance and per-layer-budget terms** in the cache policy | L3 | HOBBIT, AdapMoE | E17 | small: HOBBIT's 4.7 to 8.7% needs its full policy, which includes a lossy term |

## Rejected (they change the output)

| Idea | From | Why |
|---|---|---|
| A budget that drops experts during verification | MoE-Spec | verification output changes |
| Lower precision for some experts | HOBBIT | different weights |
| Skipping experts by sensitivity | AdapMoE | different math |
| A retrained pre-gate | Pre-gated MoE | different model |
| Lookup-table CPU kernels | T-MAC | not exact: its tables are quantised to int8 (Table 3); only one of its tricks, mirror consolidation, is lossless |

**A warning for every drafting idea (I1, I2, I9):** Lookahead decoding is exact in theory, yet its own FP16 runs diverged from plain decoding (Appendix E). Batched verification changes the order of floating-point sums. Our token-identical check (`PROGRAM.md`) is what catches this, so it runs on every change.

## What to measure first, because everything above waits on it

1. **E15a:** the PC's real RAM, GPU and PCIe speeds. No model load.
2. **E17:** llama.cpp's own expert cache on this PC, with its tuning script. Loads the model.
3. **E16:** with `LLAMA_MOE_CACHE_TRACE`: the experts per layer per token, the overlap between positions in a verify pass, the MTP layer's experts against the main model's, and the acceptance per position. Loads the model.
4. **E15b:** a timeline of one token and one verify pass (Nsight Systems). Loads the model.
