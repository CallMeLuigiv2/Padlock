# R01 fact-check (hardware)

Verdict: 29 claims checked. 17 confirmed, 2 wrong, 6 not in source, 1 unreachable, 3 uncited. The GPU spec numbers, PCIe arithmetic, CUDA Graph numbers, large-page rules and the AIDA64 figure hold up. The weak spots are the forum-based anecdotes (A100 24.9 GB/s, 5-7 us launch, one HAGS claim, the RTX 4090 pageable case), the Zen 3 link-width claim, and the Intel MLC description. Checked by fetching each cited page on 2026-12-11. Labels: "spec" is used for Wikipedia and a Microsoft doc page; Wikipedia is not a manufacturer figure (PCI-SIG), so that label is loose. No "measured" label was found to be fabricated, but several measured figures come from forum posts that do not say what the report says.

| # | Claim | Status | Note or correction | Source |
|---|---|---|---|---|
| 1 | DRAM peak 3600x8x2 = 57.6 GB/s | confirmed | Arithmetic correct; label "estimate" is right | (arithmetic) |
| 2 | AIDA64 read 54.70 GB/s, 5900X | confirmed | Value is on the hwcooling chart. Chart gives no memory speed (as report says). The report's URL is only the site root; the chart page is the one linked here | https://www.hwcooling.net/wp-content/uploads/2024/08/amd-ryzen-9-9950x-g302.html |
| 3 | KitGuru: Zen 3 bandwidth "basically the same" as Zen 2 | confirmed | Exact words; no number, as report says | https://www.kitguru.net/components/cpu/luke-hill/amd-ryzen-9-5900x-zen-3-cpu-review/9/ |
| 4 | DDR4-3600 runs 1800 MHz FCLK 1:1 | uncited | Report admits no page; standard AM4 behaviour but not checked here | none |
| 5 | CCD link: 32 B/cycle read, 16 B/cycle write | confirmed | Article is "Pushing AMD's Infinity Fabric to its Limits" (Nov 2024, Zen 4 focus) | https://old.chipsandcheese.com/?p=33218 |
| 6 | Zen 2 and Zen 3 use the same read-link width (same article) | not in source | The article never gives a Zen 3 IFOP width. The "Zen 3 figure" is not there | same |
| 7 | 32 B x 1.8 GHz = 57.6 GB/s | confirmed | Arithmetic right, but it rests on claim 6, so the Zen 3 premise is unsupported | (arithmetic) |
| 8 | CacheBench ~12,459 MB/s on a 5900X | unreachable | HTTP 403 twice; no archive allowed | https://openbenchmarking.org/result/2412282-NE-MEM64GB7376 |
| 9 | STREAM: McCalpin, sustainable bandwidth, no licence stated | confirmed | Page names McCalpin, C and Fortran, no licence text | https://www.cs.virginia.edu/stream/ |
| 10 | Intel MLC: Windows support "not stated" | wrong | Page says "supports both Linux and Windows". AMD is not mentioned (report right on that). Some options (bandwidth scan) are Linux-only | https://www.intel.com/content/www/us/en/developer/articles/tool/intelr-memory-latency-checker.html |
| 11 | RTX 4070 504 GB/s, 12 GB GDDR6X, 192-bit, 21 Gbps | confirmed | Techspot returned 403; confirmed on KitGuru and Wccftech. 21x192/8 = 504, correct | https://wccftech.com/nvidia-geforce-rtx-4070-official-5888-cores-12-gb-g6x-memory-599-us-1440p-gaming-at-100-fps/amp/ |
| 12 | L2 36 MB (KitGuru 36.8 MB "decimal") | confirmed | 36 MB is the spec. KitGuru's table says 36864 KB = 36 MiB (37.7 MB decimal), so "36.8 MB decimal" is a loose reading | https://www.kitguru.net/components/graphic-cards/dominic-moass/nvidia-rtx-4070-review-ft-gigabyte-and-palit/all/1/www.esgamingpc.com |
| 13 | 46 SMs, 5888 cores, 64 ROPs; AD104 full = 60 SMs | confirmed | 5888/46 = 128 ok. ASCII.jp says 60 to 46 SMs; it does not call 60 the full die | https://ascii.jp/elem/000/004/132/4132616/2/ |
| 14 | PCIe 4.0 x16: 32 GB/s raw, ~31.5 after 128b/130b | confirmed | 16x16/8 = 32; wiki table 31.508. Label "spec" is loose (Wikipedia, not PCI-SIG). Report URL redirects to en.wikipedia.org/wiki/PCI_Express | https://en.wikipedia.org/wiki/PCI_Express |
| 15 | A100 pinned H2D 24.9 GB/s, range 23.5-26 | not in source | Thread has no A100 or PCIe 4 figures. Only a GT 730 (3.2 GB/s) and an unnamed GPU (11.4 GB/s) | https://forums.developer.nvidia.com/t/pinned-and-pageable-memory/110544 |
| 16 | RTX 4090 pinned 24 vs pageable 6 GB/s; other system pageable ~10% slower | wrong | The 6 GB/s was traced to E-cores/misconfiguration (about 11 GB/s with E-cores off), not a typical pageable figure. The other system (RTX 4060) pinned ~13 GB/s vs pageable ~11, a gap of about 15 percent | https://forums.developer.nvidia.com/t/bandwidth-test-of-pageable-memory-is-mush-different-in-2-computer/355919 |
| 17 | CUDA guide: pinned highest, scarce, "heavyweight"; ~12 GB/s Gen3 | confirmed | All three phrases present | https://docs.nvidia.com/cuda/cuda-c-best-practices-guide/index.html |
| 18 | TCC fixes WDDM overhead; not for GeForce | confirmed | Thread says TCC unlikely to come to GeForce; report's "estimate" label is fair | https://forums.developer.nvidia.com/t/which-gpu-for-best-performance-with-tcc-and-cuda-cores-no-tensors/313949?page=2 |
| 19 | Null-kernel launch 5-7 us; WDDM "considerably more expensive" | not in source | Page only has "5 microseconds" for early GPUs, ~500K launches/s, no WDDM cost comparison | https://forums.developer.nvidia.com/t/assessing-the-impact-of-high-launch-latency-in-cuda-applications/359452 |
| 20a | HAGS: gaps 2 us off vs 20-30 us on | confirmed | Mean 2.72 vs 28.75 us. Only multi-stream event sync; single stream stays ~2 us. Report omits this scope | https://forums.developer.nvidia.com/t/increased-time-to-synchronize-streams-via-event-record-wait-when-hags-is-enabled/282181 |
| 20b | Another user reported the reverse | not in source | No reverse report on that page. GPU model (1070 Ti) also not checked | same |
| 21 | CUDA Graph: 2.5 us + ~1 ns/node vs 2 us + 200 ns/node | confirmed | Exact quote; tested on RTX 3060, Linux. "Measured by NVIDIA, not WDDM" label is right | https://developer.nvidia.com/blog/constant-time-launch-for-straight-line-cuda-graphs-and-other-performance-enhancements |
| 22 | Large pages: privilege, multiple of minimum, reserve+commit once, allocate at startup | confirmed | All present | https://learn.microsoft.com/windows/win32/memory/large-page-support |
| 23 | Q&A thread, error 1450, 48 GB machine | uncited | Not on the Microsoft doc page; no URL given. Labelled under "spec" though it is an anecdote | none |
| 24a | Decode bandwidth-bound | confirmed | "most important factor ... is memory bandwidth" | https://johannesgaessler.github.io/llamacpp_performance |
| 24b | Prefill compute-bound | not in source | Page never uses "prefill" or "decode"; only says prompt processing is fast | same |
| 25 | 5800X review: 8-12 tok/s 7B Q4, ~45 GB/s | confirmed | Present, but weak: Linux, one measured row is Llama 3.1 8B at 10.5 tok/s, 45 GB/s has no measurement behind it | https://specpicks.com/reviews/ryzen-7-5800x-cpu-llm-inference-vs-12gb-gpu-2026 |
| 26a | Nsight Systems "free download" | not in source | Page shows no price or licence. Windows is supported (confirmed) | https://developer.nvidia.com/nsight-systems/get-started |
| 26b | CUDA Graph tracing on Windows supported in release notes | not in source | Notes say nothing platform-specific; Windows exclusions listed (OS runtime, cuDNN) do not mention graphs | https://docs.nvidia.com/nsight-systems/ReleaseNotes/index.html |
| 27 | AIDA64 is commercial | uncited | True in general, no source | none |

(Row 20, 24 and 26 are split in two, giving 29 rows.)

Arithmetic: all four calculations (57.6, 504, 32/31.5, 57.6 per CCD) are correct. The one real error is the unsupported Zen 3 premise under the per-CCD ceiling.
