# <Short name>: <full title>

> Note written by <agent model> on <date> from the FULL TEXT (<link to arXiv HTML or PDF>).
> Status: unchecked | checked by <model> on <date> (corrections: <file>)

## Citation
Authors, venue, year. Links: abstract, full text, code (licence, language).

## The problem, in one paragraph

## Their setting next to ours
| | Paper | Ours |
|---|---|---|
| GPU, VRAM | | RTX 4070, 12 GB |
| CPU, RAM | | Ryzen 9 5900X, 32 GB DDR4-3600 |
| Model | | Qwen4-35B-A3B: 40 layers, 256 experts per layer, 8 active, 1 shared, MTP draft layer |
| Batch | | 1 (one person chatting) |
| OS, engine | | Windows, llama.cpp (LRU expert cache `--moe-cache-mib`, CPU share of misses) |

## How it works
Step by step, with the paper's section and figure numbers.

## What they measured
| Metric | Value | Baseline | Hardware | Section |
|---|---|---|---|---|

## Lossless?
Exactly what changes in the output, if anything. "Lossless" means the same weights and the same math, so the same tokens.

## What transfers to us, and what does not
For each part of the method: does it hold for batch 1 on one 12 GB GPU, with 256 small experts per layer and llama.cpp's existing cache? Why or why not?

## Idea candidates
For engineering to judge. Each one: the layer (L1 to L10 in `docs/PROGRAM.md`), the mechanism, what building it would take, and the expected effect with the arithmetic, or "unknown".

## Open questions
