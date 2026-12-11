# Reading list

One note per paper, from the full text, using `TEMPLATE.md`. Agents (Haiku) write
the notes, a second model (Sonnet) checks each one against the paper, and then
engineering turns the ideas into proposals in `docs/rfc/`. Started 2026-12-11.
All 23 notes are checked; the surviving ideas are in `IDEAS.md`.

| Batch | Theme | Papers | State |
|---|---|---|---|
| A | CPU and GPU working together | Fiddler; KTransformers (SOSP 2025); Efficient CPU-GPU Collaborative Inference for MoE on Memory-Limited Systems (2512.16473); DALI (2602.03495); HeteroMoE (2611.40668) | read and checked |
| B | Caching and prefetching experts | MoE-Infinity; ProMoE; HOBBIT; AdapMoE; Pre-gated MoE | read and checked |
| C1 | Drafting with offloaded experts, part 1 | SpecMoEOff (2508.21706); SP-MoE (2510.10302); MoE-SpeQ / Specter (2511.14102); MoESD (2505.19645) | read and checked |
| C2 | Drafting with offloaded experts, part 2 | MoE-Spec (2602.16052); Utility-Driven Speculative Decoding (2506.20675); Speculative Decoding for MoE: Expert Bytes, Kernel Bandwidth and the Best Draft Length (2610.34440) | read and checked |
| D | The other layers | MoE-Lightning (its roofline model); a roofline study of LLM inference; T-MAC (CPU low-bit kernels); lossless drafting from the context (REST, Lookahead decoding); Gated DeltaNet's inference cost | read and checked |

Found in the research but not read yet: EdgeMoE, SwapMoE, the two ExpertFlow
papers, PowerInfer-2, MoBiLE, Ban&Pick, MoEvolve, EasyBalance.
