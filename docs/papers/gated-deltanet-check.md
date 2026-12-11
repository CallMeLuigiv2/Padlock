# Check: gated-deltanet.md (arXiv 2412.06464)

Checked against the raw arXiv HTML (full text including appendices; the note read only up to the references). Verdict: 25 claims checked; 18 confirmed, 3 wrong, 3 not in paper, 1 could not check. One substantive error: the training-throughput row has the direction reversed (the paper says DeltaNet and Gated DeltaNet are slower than Mamba2, not faster). The "Lossless?" verdict (not applicable, it is an architecture that needs training) is confirmed; the paper makes no lossless claim and reports no decoding numbers. Idea arithmetic is correct (2 x 30 layers = 60 x per-layer state bytes); no per-expert vs per-layer mix-up. Note: the paper does give a default head dimension of 128 (ablation), which the note says is absent.

| Claim | Status | Correction | Where |
|---|---|---|---|
| Authors Songlin Yang, Jan Kautz, Ali Hatamizadeh | confirmed | NVIDIA affiliation; Yang's work done during NVIDIA internship | header |
| Title "Gated Delta Networks: Improving Mamba2 with Delta Rule" | confirmed | | header |
| Submitted 9 Dec 2024, v3 6 Mar 2025, cs.CL/cs.LG | could not check | Dates and categories not in the HTML text | n/a |
| "Listed as ICLR 2025" | not in paper | HTML does not state the venue | n/a |
| Code github.com/NVlabs/GatedDeltaNet | confirmed | | Abstract/Sec 1 |
| Mamba2 decays whole state with one gate; delta rule replaces one association; combined | confirmed | Gate alpha_t -> 0 clears memory; alpha_t -> 1 gives pure delta rule | Sec 1 |
| Eq. 10: S_t = S_{t-1}(alpha_t(I - beta_t k k^T)) + beta_t v k^T | confirmed | | Sec 3.1, Eq. 10 |
| alpha_t in (0,1), data-dependent gate | confirmed | | Sec 3.1 |
| Table 1 (recurrence) | wrong (label) | Table 1 compares linear RNNs and their online-learning objectives, not a recurrence statement | Sec 3.1, Table 1 |
| Alpha as adaptive weight decay in SGD view | confirmed | beta_t is the adaptive learning rate | Sec 3.1 |
| State per head S_t in R^{d_v x d_k} | confirmed | | Sec 2.1 |
| "State fixed in size (Section 3.2, Section 3.4)" | confirmed | "fixed state size" appears in the S-NIAH case study and hybrid discussion | Sec 3.2, 3.4 |
| Chunkwise algorithm, chunk size C, matmul-friendly | confirmed | Via WY representation | Sec 3.3, 2.1 |
| "Neither recurrent nor parallel form ideal for training" in Sec 2.1 | confirmed | | Sec 2.1 |
| H1 = Gated DeltaNet + SWA; H2 = Mamba2 + Gated DeltaNet + SWA | confirmed | Fig. 1 caption; stack order Mamba2, GatedDeltaNet, SWA | Sec 3.4, Fig. 1, Table S.2 |
| SWA window 2K | confirmed | "Samba and our hybrid models using a sliding window size of 2K" | Sec 4 setup |
| 1.3B models; 1x H100 | confirmed | 1.3B on 100B FineWeb-Edu tokens; throughput on a single H100; also 340M and 400M ablations | Sec 4, Fig. 3, App. B.2 |
| Fig. 3 range 2K x 16 to 16K x 2 | confirmed | Seq length x batch | Fig. 3 |
| "Mamba2 2-3K tokens/s slower than (Gated) DeltaNet" | wrong | Reversed. Paper: DeltaNet and Gated DeltaNet "are slightly slower than Mamba2 (2-3K tokens/sec)" | Sec 4, Throughput Comparison |
| Decoding throughput not stated | confirmed | No decoding or inference benchmarks; only training throughput | whole paper |
| Linear attention "substantially reduc[es] memory" quote | confirmed | Sec 1 wording is about linear Transformers in general | Sec 1 |
| "No per-layer state size or head count appear in the text" | wrong (partly) | Head count is not given, but default head dimension 128 is stated, with 64 and 256 ablated (400M models) | App. B.2, Table S.1 |
| Gate and delta update is a small rank-1 update, memory-bound at batch 1 | not in paper | Our inference; not discussed in the paper | n/a |
| Qwen4: 30 DeltaNet + 10 attention layers | not in paper | Model fact outside the paper | n/a |
| Lossless: not applicable | confirmed | No lossless claim anywhere | n/a |

## Idea-candidate arithmetic
- Traffic = 2 x state bytes per layer, times 30 layers = 60 x per-layer state bytes: correct. State bytes per layer = heads x d_k x d_v x bytes per element: matches the paper's S in R^{d_v x d_k} per head.
- No numeric values are computed, so there are no expert/layer confusions.
