# moe-infinity.md fact-check (arXiv 2401.14361 v3, raw HTML)

Verdict: 22 claims checked. 20 confirmed, 2 wrong, 0 not in paper, 0 could not check. The numbers, hardware, models, section references and the "lossless by design, not verified by the paper" verdict all match. The two errors are about how the history store (EAMC) replaces entries and how the paper's reuse finding is described. The idea-candidate arithmetic is correct.

| Claim | Status | Correction | Where in paper |
|---|---|---|---|
| TPOT avg 155 ms; vLLM 485, DeepSpeed 737, Mixtral-Offloading 1250, Ollama 2590 | confirmed | | Table 1 |
| GPU idle 51 ms; vLLM 254; Ollama 2073 | confirmed | | Table 1 |
| Single RTX A5000 24 GB, PCIe 4.0; host memory 32 GB to 1 TB by model | confirmed | | Table 1 caption; Sec 5 Hardware (32 GB DeepSeek, 1 TB Arctic) |
| Models: DeepSeek-V2-Lite, Mixtral, Switch, NLLB, Arctic | confirmed | | Sec 5 Models |
| Batch 1 in latency runs | confirmed | | Abstract, Sec 1 |
| Speedup 3.1-16.7x (abstract) vs 2.7-13.7x (Sec 6) | confirmed | the two ranges really do disagree | Abstract; Sec 6 |
| Long context 2^12 to 2^17: compute 50 to 160 ms; on-demand adds 137 ms; buffer 3 GB to 1 GB | confirmed | buffer is above 3 GB before 2^15, 2 GB at 2^16, 1 GB at 2^17 | Sec 5.1, Fig 8 |
| Expert search 21 us (1K EAMs), 226 us (10K), under 1% | confirmed | | App B.1 |
| EAMC lowest latency at about 120 entries, 290-task mix | confirmed | also says 3% of requests | Sec 5.2, Fig 9 |
| Recovery about 50 requests within dataset, about 30 across | confirmed | | Sec 5.2, Table 3 |
| EAM per layer x expert, iEAM summed into rEAM; cosine match on flattened vectors | confirmed | | Sec 4.3, 4.5 |
| PredictEAM: sum matched EAMs, row-normalise, layer-proximity (1-(i-l)/L) | confirmed | | Sec 4.5, Fig 5 |
| Eviction priority p = (p_eam+eps)(1-layer/L)/n_token, lowest evicted, early layers favoured | confirmed | Algorithm 1 steps 8-19 (note says 8-17) | Alg 1; Sec 4.6 |
| Prefetch of next layer's predicted experts after each routing decision; detail omitted "for brevity" | confirmed | | Sec 4.6, 4.7 |
| Attention + KV on GPU, never evicted; experts 90-99% of parameters; one I/O thread saturates PCIe 4.0 | confirmed | | Sec 2; App B.2 |
| EAMC replacement "keeps recent and similar entries" | **wrong** | The new EAM replaces the MOST similar stored one (shortest cosine distance), to record the newest and keep DIVERSITY | App B.1, Fig 10 |
| "The paper's claim is about multi-request reuse" (transfers section) | **wrong** | The paper's reuse finding is the opposite: reuse is skewed WITHIN one request and flattens across many requests; the history (EAMC) is used to match a new request to a past pattern | Sec 1 Contribution 1; Sec 4.2 |
| Evidence is for about 100-expert models (fewer than 5% of experts reused) | confirmed | Mixtral about 25% | Sec 4.1 |
| PCIe 24 GB/s (Table 1) vs 32 GB/s (Sec 5) | confirmed | | Table 1; Sec 5 |
| Venue not stated, only "ICML" keyword; code URL | confirmed | | Front matter |
| Lossless verdict: no quantization, skipping or retrained gate; no equivalence claim | confirmed | Paper never discusses output equality | whole paper |
| Idea 1 and 2 arithmetic | confirmed | 12/8 = 1.5 MiB; 40 x 12 = 480 MiB; 48 MiB = 2.0 ms at 24 GB/s, 1.5 ms at 32; token 25 to 27.8 ms; 5-8% ok; 480 MiB = 21 ms / 15.7 ms ok | n/a |

Note: the Mixtral 836 ms figure and the 1.4x gain over BrainStorm and Mixtral-Offloading are in the text of Sec 5.1 (the note says the text does not reproduce Figure 7; it gives these two numbers).
