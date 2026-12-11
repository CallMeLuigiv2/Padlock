> Written by a research agent (Haiku). Checked by a second model (Sonnet) on 2026-12-11: see `R07-check.md`. Where the check disagrees with this text, the check wins.

# R07: Communication layer for the Padlock / llama-server stack

Scope: read-only web research. Nothing was downloaded, installed or run. Labels: **spec** = documented by the project or vendor; **measured by <source>** = a benchmark someone published; **estimate** = my reading. "unknown" and "not found" mean the search did not settle it. Many sources below are forum posts or third-party blogs, not primary docs. Treat them as leads to check on the real build.

## 1. Engine to server to client

**Streaming transport**

- **llama-server:** SSE. The README says streaming "uses a different response format" and responses "are sent using the Server-sent events standard." It also says browser `EventSource` cannot be used because it has no POST support. (spec, https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- **llama-server keep-alive:** `--sse-ping-interval` (default 30 s) and the per-request `sse_ping_interval` option emit comment pings during silent streams. (spec, same README)
- **Ollama native API:** NDJSON (`application/x-ndjson`), one JSON object per line, not SSE. The final line has `"done": true, "done_reason": "stop"`. (spec, https://docs.ollama.com/api/streaming). The page does not list `eval_count` or `total_duration`, so those fields are unconfirmed.
- **Ollama OpenAI-compatible `/v1` endpoints:** not checked. They probably use SSE, but that is unknown.
- **vLLM:** the OpenAI-compatible server is documented as SSE with `data:` lines. I could not fetch the vLLM doc page (HTTP 429), so this is unverified. Source for the claim: https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html (not read).
- **SGLang:** not researched. Transport unknown.

**Cancellation and whether GPU work stops**

- **llama-server:** No cancel endpoint and no documented behaviour on client disconnect appear in the README. A search snippet mentions an SSE replay buffer where generation survives an HTTP disconnect. I could not confirm this. (unknown; check the code). The web UI issue https://github.com/ggml-org/llama.cpp/issues/20921 reports problems with the Cancel action.
- **llama-server code:** I fetched `tools/server/server.cpp` from master. The fetched content covered process shutdown (SIGINT/SIGTERM, `shutdown_handler`, `server_run_instance` clean-up, `/slots` routes). Per-request disconnect and cancel code is not in that file. Its per-request code lives in `server_context` and `server_http` (names as the fetch reported them). `SERVER_TASK_TYPE_CANCEL` was not found in master, but a search snippet quoted it from a mirror, so the version matters. Source: https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/server.cpp. Next step: grep `server-context.cpp` and `server-http.cpp` in the repo at the pinned commit.
- **vLLM:** a vLLM forum reply says the HTTP disconnect triggers an abort and the request is removed from the scheduler queue. The same reply says there is no server-side endpoint to abort by ID. This is a forum answer, not docs. Source: https://discuss.vllm.ai/t/how-is-vllm-handling-internal-queue-requests/2615.md. Whether the GPU stops at the next step depends on how often abort is checked. unknown.
- **Ollama:** no cancel mechanism documented on the streaming page. Closing the connection is the only documented client action. (spec, the same docs page)
- **Estimate:** to stop GPU work in any of these servers, the client should close the connection and confirm, with a log line or timing check, that the server releases the slot and the GPU goes idle. Do not assume it.

**Per-token overhead**

- No published per-token transport overhead for llama-server, vLLM, SGLang or Ollama was found. unknown.
- Estimate: per-token SSE or NDJSON framing is small next to a decode step on this model (36-40 tok/s, so about 25 ms per token, from the project's own memory notes). Measure with timestamps at the client.

## 2. Local transport choices (Windows and Linux)

No published head-to-head covers all four options on Windows. The figures below come from different hardware and methods.

- **Linux, pipes vs Unix sockets vs loopback TCP:** median latency about 4.3 µs (pipe), 1.6 µs (Unix domain socket), 7.4 µs (loopback TCP). measured by a 2015 test by Kamal Marhubi, https://kamalmarhubi.com/blog/2015/06/10/some-early-linux-ipc-latency-data. Old hardware and kernel.
- **Node.js IPC:** loopback TCP about 334 µs vs Unix domain socket about 130 µs. measured by a blog post, https://nodevibe.substack.com/p/the-nodejs-developers-guide-to-unix. Method and hardware not stated.
- **Windows named pipe vs loopback TCP (Go):** about 158 µs (named pipe) vs 287 µs (TCP) at the smallest message size. measured by https://github.com/selcux/ipc-benchmark. Hardware not given.
- **Throughput:** a message-rate test lists Unix sockets ahead of TCP and FIFOs. FIFOs about 265,823 msg/s. measured by https://github.com/ajb/ipc-bench. Not a latency test.
- **Windows TCP loopback fast path:** Microsoft says it lowers latency and jitter. Round-trip numbers were not readable. https://learn.microsoft.com/en-us/archive/blogs/wincat/fast-tcp-loopback-performance-and-low-latency-with-windows-server-2012-tcp-loopback-fast-path
- **Shared memory:** no figures found. unknown.
- **What llama.cpp, Ollama and LM Studio use between their own processes:** not found. llama-server to Padlock is plain HTTP over loopback as far as I know (estimate; not checked in source). Ollama's client talks HTTP. LM Studio: unknown.
- **Estimate for this stack:** the transport is not the bottleneck. Loopback TCP is at most a few hundred microseconds per message on the measurements above, which is small next to a 25 ms decode step. Named pipes or Unix sockets would save little per token. Pick by what the tools expect: HTTP for `llama-server` and the benchmark app, which others will call. Keep the control channel (start, stop, lock) separate and measure it on the PC.

## 3. CPU to GPU inside the engine

- **What the sources describe:** the llama.cpp MoE docs describe placing expert weights on the CPU with `--cpu-moe` and `--n-cpu-moe N`, and per-tensor placement with `-ot`/`--override-tensor`. (spec, https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md; also https://huggingface.co/blog/Doctor-Shotgun/llamacpp-moe-offload-guide). One source says the stock `--n-cpu-moe` route runs experts on the CPU, not through PCIe streaming. Disagreement, unverified.
- **Weight traffic, not activation traffic:** a GitHub feature issue describes copying only the used expert rows CPU to GPU, and says the PCIe link is mostly idle at steady state (https://github.com/ggml-org/llama.cpp/issues/20757). The sources I read describe weight copies, mainly for prompt batches, not per-layer activation transfers. So the premise of "per-token activation transfer over PCIe, per layer" is **not confirmed** for llama.cpp. unknown for other engines.
- **Newer expert cache:** `--moe-cache-mib` (default 0, disabled) keeps hot experts on the GPU. One write-up reports a 2.2x decode speed-up on an RTX 5090 with `--cpu-moe`. (single report; https://www.developersdigest.tech/blog/llama-cpp-moe-offload-n-cpu-moe-vs-moe-cache-2026). Check the build with `llama-server --help | grep moe-cache`.
- **CUDA primitives, costs:**
  - per-call CUDA overhead of about 5 to 50 µs, cited as typical on a forum (estimate). https://forums.developer.nvidia.com/t/the-change-of-speed-when-copying-data-between-host-and-device/176003
  - about 1.1 µs per host-to-device transfer over PCIe Gen3 x16 (a forum figure, not a benchmark). Same thread.
  - a report of host-to-device launch time jumping from about 2 µs to about 200 µs for copies of 24 KB or less with write-combined pinned memory. A forum report, unverified. https://forums.developer.nvidia.com/t/cudamemcpyasync-h2d-launch-takes-more-time-with-24576-bytes/306303
  - pageable memory is staged, which blocks true async copies; pinned memory is needed for async overlap (spec-level, https://nvidia.github.io/cuda-rust/cuda-oxide/async-programming/overlapping-transfers-and-compute.html)
  - zero-copy memory is uncached on the device side on some parts, so kernels reading it repeatedly can be slow (a Tegra K1 forum thread, https://forums.developer.nvidia.com/t/cuda-memory-performance/46562). Not a verdict for an RTX 4070.
- **Benchmark to use:** Comm|Scope measures latency and bandwidth for pinned and zero-copy transfers (https://research.spec.org/icpe_proceedings/2019/proceedings/p209.pdf). No numbers from it were read. Measure on the PC.

## 4. Contracts other tools expect

- **OpenAI Responses streaming:** typed semantic events over SSE. Events include `response.output_text.delta` (field `delta`), `response.function_call_arguments.delta` (raw JSON to append, parse at the end), and `response.completed` (carries the final Response object with usage). Source: https://developers.openai.com/api/docs/guides/streaming-responses ; event list https://developers.openai.com/api/reference/resources/responses/streaming-events. The `[DONE]` sentinel is not confirmed for Responses. unknown.
- **OpenAI Chat Completions streaming:** SSE `data:` lines with `choices[].delta`, tool calls as `delta.tool_calls` pieces, and usage only if requested. Not re-verified in this pass. unknown for details.
- **Anthropic Messages streaming:** `message_start`, then per content block `content_block_start`, `content_block_delta` (types `text_delta`, `input_json_delta`, `thinking_delta`), `content_block_stop`, then `message_delta` (stop reason and usage), then `message_stop`. `ping` events can appear. Source: https://platform.claude.com/docs/en/api/messages-streaming . One snippet says the usage in `message_delta` is cumulative. Not confirmed against the full page.
- **Which local servers implement which:**
  - llama-server: OpenAI-style SSE; Anthropic Messages support not checked. unknown.
  - Ollama: native NDJSON; OpenAI-compatible `/v1` not checked. unknown.
  - vLLM, SGLang: OpenAI-compatible; Anthropic and Responses support not checked. unknown.
- **Usual incompatibilities:** not researched in full. The likely pain points are tool-call argument deltas (partial JSON per chunk), where the `usage` block appears (end of stream or only on request), and stop-reason names. Verify against each server's actual output on the real build before claiming compatibility.

## 5. Observability

- **llama-server `/metrics`:** off by default; enabled with `--metrics` or `LLAMA_ARG_ENDPOINT_METRICS=1`. Prometheus text format. Metric names begin with `llamacpp:` (for example `llamacpp:prompt_tokens_total`). The exact list of names was not readable. (spec for the flag, https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- **llama-server `/slots`:** on by default; disable with `--no-slots` or `LLAMA_ARG_ENDPOINT_SLOTS`. Can expose prompts and user data, so treat it as sensitive. `GET /slots` and `POST /slots/:id_slot` are registered in `server.cpp`. The fields returned were **not found** in the fetched content. (spec for the flags; fields unknown)
- **llama-server response timings:** `timings` in responses with `predicted_per_second` (spec). `timings_per_token` (default false) adds per-token speed. `return_progress` (default false) adds `prompt_progress` with `total`, `cache`, `processed`, `time_ms`. The field name `tokens_per_second` does **not** appear in the README; `predicted_per_second` does.
- **Queue time:** not documented as a field. unknown.
- **Ollama:** timing in the final NDJSON object (`done`, `done_reason`). Other duration fields unconfirmed.
- **vLLM, SGLang:** Prometheus metrics exist in vLLM and SGLang per community reports, but I did not verify metric names. unknown.
- **OpenTelemetry:** not found for llama-server. unknown.
- **Practical plan:** have Padlock timestamp each request on its side (send, first byte, first token, done). Read `timings` from the final response. Scrape `/metrics` only when the flag is on. Do not rely on `/slots` in shared or public benchmark output.

## Gaps and next checks

1. Read `tools/server/server-context.cpp` and `server-http.cpp` at the pinned commit to settle disconnect and cancel behaviour, and whether the GPU work stops (the grep for cancel and `is_connection_closed` style checks was not run).
2. Confirm the `/metrics` names and the `/slots` fields from a running build (read-only GET).
3. Measure the real round trip for loopback HTTP and a named pipe on the PC, with the model not loaded (to respect the memory guard).
4. Check Anthropic and Responses support in llama-server and Ollama on the actual build.
5. Confirm the MoE data path (activations vs weights) for the pinned llama.cpp version before designing any per-layer transfer.

## Sources

- https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/server.cpp
- https://github.com/ggml-org/llama.cpp/issues/20921
- https://github.com/ggml-org/llama.cpp/issues/20757
- https://docs.ollama.com/api/streaming
- https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html (not read; 429)
- https://discuss.vllm.ai/t/how-is-vllm-handling-internal-queue-requests/2615.md
- https://developers.openai.com/api/docs/guides/streaming-responses
- https://developers.openai.com/api/reference/resources/responses/streaming-events
- https://platform.claude.com/docs/en/api/messages-streaming
- https://kamalmarhubi.com/blog/2015/06/10/some-early-linux-ipc-latency-data
- https://nodevibe.substack.com/p/the-nodejs-developers-guide-to-unix
- https://github.com/selcux/ipc-benchmark
- https://github.com/ajb/ipc-bench
- https://learn.microsoft.com/en-us/archive/blogs/wincat/fast-tcp-loopback-performance-and-low-latency-with-windows-server-2012-tcp-loopback-fast-path
- https://huggingface.co/blog/Doctor-Shotgun/llamacpp-moe-offload-guide
- https://www.developersdigest.tech/blog/llama-cpp-moe-offload-n-cpu-moe-vs-moe-cache-2026
- https://forums.developer.nvidia.com/t/the-change-of-speed-when-copying-data-between-host-and-device/176003
- https://forums.developer.nvidia.com/t/cudamemcpyasync-h2d-launch-takes-more-time-with-24576-bytes/306303
- https://forums.developer.nvidia.com/t/cuda-memory-performance/46562
- https://nvidia.github.io/cuda-rust/cuda-oxide/async-programming/overlapping-transfers-and-compute.html
- https://research.spec.org/icpe_proceedings/2019/proceedings/p209.pdf
- https://docs.ollama.com/api/streaming
