> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R01-check.md`. Where the check disagrees with this text, the check wins.

# R01 Hardware limits: Ryzen 9 5900X, DDR4-3600 dual channel, RTX 4070 (Windows 11)

Labels: **spec** (vendor or spec database), **measured by <source>**, **estimate** (arithmetic from cited numbers), **unknown** (not found in this search pass).

## 1. RAM bandwidth

- **Theoretical:** 3600 MT/s x 8 bytes x 2 channels = 57.6 GB/s. **estimate** (arithmetic; standard 64-bit DDR channel width, no page fetched for this line).
- **Measured, AIDA64 read:** about 54.70 GB/s for the 5900X in an hwcooling.net AIDA64 chart. **measured by AIDA64 (via hwcooling.net).** The memory speed used is not confirmed from the chart snippet; the exact page URL was not confirmed. Treat as unverified: https://www.hwcooling.net (AIDA64 memory read chart series).
- **Zen 3 vs Zen 2:** KitGuru reports Zen 3 memory bandwidth "basically the same" as Zen 2 in its 5900X review. No number in the snippet. https://www.kitguru.net/components/cpu/luke-hill/amd-ryzen-9-5900x-zen-3-cpu-review/9/
- **Clocks:** on AM4, DDR4-3600 runs with memory clock and Infinity Fabric (FCLK) both at 1800 MHz (1:1). Source: a search snippet quoting AM4 clock-domain behaviour; the originating page was not fetched. **spec-level, unverified URL.**
- **Per-CCD read link:** Chips and Cheese reports a 32 bytes/cycle read link per core complex (CCD) and a 16 bytes/cycle write link, and says Zen 2 and Zen 3 use the same read-link width (their Zen 4 article is the source; Zen 3 figure is from the same article's comparison). https://old.chipsandcheese.com/?p=33218
- **Per-CCD ceiling (estimate):** 32 B/cycle x 1.8 GHz FCLK = 57.6 GB/s, the same number as DRAM theoretical peak. So one CCD's link would not be the first limit at DDR4-3600; the DRAM channels are. **estimate**, derived from the link width above.
- **Cores needed to saturate memory:** **unknown.** No published 5900X core-count scaling curve was found.
- **Other tools reported:** a CacheBench run on a 5900X (4 x 16 GB DDR4-3600) gave about 12,459 MB/s read, which is a different tool and not comparable to AIDA64. https://openbenchmarking.org/result/2412282-NE-MEM64GB7376&export=html (single result, not verified).
- **STREAM:** the standard bandwidth benchmark (sustainable bandwidth, TRIAD). Maintained by John McCalpin. Licence not stated on the page; check the source files. https://www.cs.virginia.edu/stream/
- **Intel MLC:** measures latency and bandwidth under load. The page describes Intel processors only; AMD and Windows support are not stated in the fetched text. Licence and price not stated. https://www.intel.com/content/www/us/en/developer/articles/tool/intelr-memory-latency-checker.html

## 2. GPU: RTX 4070

- **Memory bandwidth:** 504 GB/s, 12 GB GDDR6X, 192-bit bus, 21 Gbps. **spec.** https://www.techspot.com/specs/gpu/254404-nvidia-geforce-rtx-4070.html
- **L2 cache:** 36 MB. **spec** (multiple reviews; KitGuru gives 36.8 MB decimal). https://www.kitguru.net/components/graphic-cards/dominic-moass/nvidia-rtx-4070-review-ft-gigabyte-and-palit/all/1/www.esgamingpc.com
- **SM count:** 46 SMs, 5888 CUDA cores, 64 ROPs. **spec.** https://wccftech.com/nvidia-geforce-rtx-4070-official-5888-cores-12-gb-g6x-memory-599-us-1440p-gaming-at-100-fps/amp/ (the AD104 die has 60 SMs in full form; ASCII.jp confirms the disabled-SM count: https://ascii.jp/elem/000/004/132/4132616/2/)
- **Achieved bandwidth for memory-bound kernels (GEMV):** **unknown.** No measured figure found. Plan: measure with a copy kernel (device-to-device) on this card; typical achieved fraction is an estimate only and must be measured.

## 3. PCIe 4.0 x16

- **Theoretical:** 16 GT/s x 16 lanes / 8 = 32 GB/s per direction raw; about 31.5 GB/s after 128b/130b encoding. **spec.** https://www.wikipedia.org/wiki/PCIe
- **Pinned host-to-device, measured (anecdotal):** about 24 to 26 GB/s on PCIe 4.0 x16 (one A100 H2D report of 24.9 GB/s; a range of 23.5 to 26 GB/s). **measured by forum users, unverified.** https://forums.developer.nvidia.com/t/pinned-and-pageable-memory/110544
- **Pageable:** one RTX 4090 report: about 24 GB/s pinned vs about 6 GB/s pageable. Another system showed pageable only about 10% slower. Results depend on host memory setup. **measured by forum users, unverified.** https://forums.developer.nvidia.com/t/bandwidth-test-of-pageable-memory-is-mush-different-in-2-computer/355919
- **NVIDIA guidance:** pinned memory gives the highest host-device bandwidth; it is a scarce resource and pinning is "a heavyweight operation." The guide's example figure (about 12 GB/s on PCIe Gen3 x16) is for Gen3. https://docs.nvidia.com/cuda/cuda-c-best-practices-guide/index.html (section 10.1)
- **Small-copy latency (a few KB):** **unknown.** Not found in this pass. Measure with `cudaMemcpyAsync` in a timed loop, pinned and pageable.
- **Windows-specific PCIe numbers:** **unknown**, beyond the forum reports above (which are not labelled by OS).

## 4. Windows-specific CUDA costs

- **WDDM vs TCC:** TCC removes WDDM's launch batching and overhead, but only on GPUs that support it. Forum users report switching WDDM to TCC fixes launch variance; the GeForce RTX 4070 is a consumer card and the thread says TCC is generally not available on GeForce parts. **Treat TCC as unavailable on this card (estimate; not confirmed).** https://forums.developer.nvidia.com/t/which-gpu-for-best-performance-with-tcc-and-cuda-cores-no-tensors/313949?page=2
- **Kernel launch overhead on WDDM:** a forum post gives about 5 to 7 microseconds for a null kernel in well-configured setups and says WDDM launches are "considerably more expensive." Figures are anecdotal. https://forums.developer.nvidia.com/t/assessing-the-impact-of-high-launch-latency-in-cuda-applications/359452
- **HAGS:** one user measured inter-kernel gaps rising from about 2 us (HAGS off) to 20 to 30 us (HAGS on) on a GTX 1070 Ti; another user reported the reverse. **Conflicting anecdotes; no controlled result.** https://forums.developer.nvidia.com/t/increased-time-to-synchronize-streams-via-event-record-wait-when-hags-is-enabled/282181
- **CUDA Graphs:** on Ampere, launch CPU overhead for straight-line graphs is about 2.5 us plus about 1 ns per node for graphs with 10+ nodes (versus 2 us plus 200 ns per node before). **measured by NVIDIA (Ampere-era, not WDDM-specific).** https://developer.nvidia.com/blog/constant-time-launch-for-straight-line-cuda-graphs-and-other-performance-enhancements
- **Pinned-memory limits on Windows:** **unknown.** The CUDA search did not return Windows-specific pinned limits.
- **Large pages (SeLockMemoryPrivilege):** VirtualAlloc with MEM_LARGE_PAGES needs the lock-memory privilege, sizes must be a multiple of GetLargePageMinimum, and the allocation must be reserved and committed in one call. Microsoft advises allocating large pages once at startup. A Microsoft Q&A thread reports error 1450 even with the privilege enabled on a 48 GB machine (no resolution shown). **spec** (Microsoft docs). https://learn.microsoft.com/windows/win32/memory/large-page-support
- **Whether large pages help GPU transfers:** **unknown.**

## 5. CPU kernels (AVX2, Q4 dequant, llama.cpp)

- **AVX2 Q4 dequant + dot cost on Zen 3:** **unknown.** No measured instruction-level figure found.
- **Decode is bandwidth-bound:** single-token decode is bandwidth-limited; prefill is compute-bound. https://johannesgaessler.github.io/llamacpp_performance
- **Zen 3 end-to-end (weak source):** a Ryzen 7 5800X review reports 8 to 12 tok/s on 7B-class Q4 models and estimates about 45 GB/s effective bandwidth. Methodology not verified. https://specpicks.com/reviews/ryzen-7-5800x-cpu-llm-inference-vs-12gb-gpu-2026
- **How close llama.cpp gets to peak bandwidth:** **unknown.** No published "percent of peak" figure for Zen 3 found.

## 6. Free measurement tools (Windows)

- **STREAM** (C, Fortran; free; licence to check). https://www.cs.virginia.edu/stream/
- **Intel MLC** (Intel-focused; AMD and Windows support unverified). https://www.intel.com/content/www/us/en/developer/articles/tool/intelr-memory-latency-checker.html
- **AIDA64** (commercial; the figure above is from it).
- **NVIDIA Nsight Systems** (free download; CUDA Graph tracing on Windows is supported in recent release notes; open-source status **unknown**). https://developer.nvidia.com/nsight-systems/get-started and https://docs.nvidia.com/nsight-systems/ReleaseNotes/index.html
- **Own probes (recommended):** a small CUDA program timing pinned vs pageable `cudaMemcpyAsync` over sizes from 4 KB to 1 GB, a null-kernel launch loop, and a device-to-device copy kernel for GPU bandwidth. These fill the **unknown** entries above.

## Gaps to close next

1. Confirm the 54.70 GB/s AIDA64 figure and its memory speed.
2. Find a 5900X scaling curve (threads vs bandwidth).
3. Small-copy latency and Windows pinned-memory limits.
4. Achieved GPU bandwidth for GEMV (measure locally).
5. Whether HAGS on or off changes WDDM launch latency on this driver (controlled test).
