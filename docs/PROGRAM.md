# How this project is run

Started 2026-12-11. Padlock grows from a harness around Ollama into its own
server and engine for one mixture-of-experts model on one consumer PC. It is
run like a small company: every idea is written down, drawn, measured,
checked by someone other than its author, and only then kept.

## The goal

Make one model (Qwen4-35B-A3B, the abliterated `mix-31g` build) write as fast
as this PC allows, **without changing the model**: the same weight file and the
same math. Only where and when the work runs may change. Then show that it is
faster, by how much, and why, with measurements anyone can repeat.

**"Lossless" means here:** with randomness off, on a fixed set of prompts, the
new engine writes the same tokens as the reference engine. If a change
reorders arithmetic and a last digit moves, the difference is shown and
explained, and the task evals must score the same. A change that loses quality
is not a speedup. It is a different model.

## Any PC, not only ours

The owner's PC is the first reference machine, not the target. Nothing is
hard-coded to it. Every setting the engine uses comes from a **profile measured
on the PC it runs on**:

1. **Probe** (runs first on a new PC, before anything else). It reads the
   hardware: CPU features, cores, RAM, GPU memory, the PCIe link. It measures
   the real speeds of RAM, GPU memory and the PCIe link. It reads the model
   file's header (the method of R05) and works out the speed ceiling and a
   starting placement for this PC.
2. **Tune.** Short real runs that search the settings, the way llama.cpp's
   `scripts/moe-cache-tune.py` searches its two cache settings, but for every
   setting at once (placement, expert cache size and CPU share, threads,
   batch, draft depth, context). Each candidate must pass the
   token-identical check.
3. **Profile.** Writes `profile.json` (for programs and AI agents) and a
   plain report (for people). It also writes the configuration that won.
4. **`AGENTS.md`** tells any AI agent how to read the profile, which settings
   exist, what each one costs, and how to re-tune after a change (new GPU,
   more RAM, another model).

The benchmark app (W6) is the window onto the same probe. A person sees their
PC's numbers and can share them; an agent reads the JSON.

## Languages (decided by the owner, 2026-12-11)

Code goes where the measurements say time goes:

- **C, C++ and CUDA** for everything on the path of every token: kernels,
  placement, the expert cache, scheduling, CPU-GPU copies, the server around the
  engine, and the probe's bandwidth tests (Python cannot measure memory speed).
  The fork keeps llama.cpp's own languages: C for ggml, C++17 for llama.
- **Python** for what runs once per request or once per session: starting and
  stopping the server, the sandbox, the terminal app, the reports. Rewriting
  these would not change a single tok/s. If the timeline (E15b) ever shows
  them costing time per token, they move down.
- **Build speed comes from settings, not from the language.** Build CUDA only
  for the GPUs that are present (`CMAKE_CUDA_ARCHITECTURES`, `89` for an RTX
  4070), use Ninja, and use a compiler cache (ccache or sccache).

## The PC everything is measured on

| Part | What it is | On paper |
|---|---|---|
| CPU | AMD Ryzen 9 5900X, 12 cores / 24 threads, two CCDs, AVX2 | |
| RAM | 2 x 16 GB DDR4-3600, dual channel | 57.6 GB/s |
| GPU | NVIDIA RTX 4070, 12 GB | 504 GB/s |
| Link | PCIe 4.0 x16 | about 32 GB/s each way |

The "on paper" figures are specs. What the parts really reach is research
R01 and experiment E15.

## Who does what

| Role | Who | Output |
|---|---|---|
| Owner | the project's owner | the decisions: what gets built, what is good enough |
| Research | Haiku or Sonnet agents | reports in `docs/research/`, every claim with a source |
| Verification | a model that is NOT the author's | a check of every report, change and number before it is kept |
| Engineering | Opus or Fable | proposals, diagrams, code, experiments |
| Measurement | engineering, under the rules below | lab notebook entries in `docs/LAB-NOTEBOOK.md` |
| Teaching | engineering | lesson videos for the owner, kept OUTSIDE this repository |

No model checks its own work.

## The path of every idea

1. **Proposal** (`docs/rfc/NNNN-name.md`). The problem, the idea, the expected
   gain with the arithmetic behind it, what could go wrong, and how it will be
   measured. The expected gain is written before any measurement, so a result
   can surprise us.
2. **Schema** (`docs/diagrams/`). How the parts interact: what runs where,
   what data moves between CPU, GPU, RAM and SSD, and in what order.
3. **Statechart** (`docs/statecharts/`), for anything that moves between
   states: a TLA+ model checked by TLC, drawn as a Mermaid statechart (the
   pstack `/statechart` skill), with the shortest path to any state that
   breaks a rule.
4. **Owner's questions.** The owner reads the schema and statechart and asks.
   Answers go into the proposal.
5. **Baseline.** Measure the current engine on the same protocol first.
6. **Build**, on a branch.
7. **Benchmark**, under the measurement rules below.
8. **Correctness:** the token-identical check and the task evals.
9. **Review** by a different model (`docs/reviews/`).
10. **Keep or drop.** The notebook records the result either way. A dropped
    idea with a clear reason is a result too.
11. **Lesson.** A video for the owner on what was done and why, made after
    the step is proven. It is not stored in this repository.

## Measurement rules

Taken from the lab notebook so far, and binding for every number we publish:

- The same prompts, settings and model file for every arm. Arms are
  interleaved, not run one after the other.
- Warm and cold numbers are reported separately. The first request after a
  load is not mixed with the rest.
- Medians with the full range, and the number of trials. A difference
  smaller than the noise between two runs of the same arm is "no difference".
- Every run records the hardware, driver, engine commit and settings, and
  keeps its raw output.
- The PC is quiet while a benchmark runs (no browser, no video).
- Memory is checked before every model load (`python -m paddock doctor`).
  See `THREAT-MODEL.md`, "Memory".
- Before a speedup is reported, it passes the pstack `benchmark-checklist`:
  what limits the speed, whether the work really happened, and whether it
  repeats.

## The layers, and the research behind each

Every layer gets its own research, its own schema, and a check that fits it.

| # | Layer | The question it answers | Research | Checked by |
|---|---|---|---|---|
| L1 | Hardware | What can each part really do? | R01, E15a | measurement |
| L2 | Model | What does one token read, and from where? | R04, R05 | the file's own header |
| L3 | Placement | Which weight lives in VRAM, pinned RAM or the mapped SSD? | R02, R03 | Lean (invariants), Bend, measurement |
| L4 | Routing | Which experts does the router pick, how unevenly, and can the next ones be guessed early? | R02, E16, R08 | measurement, Lean |
| L5 | Kernels | The CPU (AVX2) and CUDA code for the quantized math | R01, R06 | token-identical check, measurement |
| L6 | Execution | In what order CPU and GPU work, how they overlap, streams, CUDA Graphs | R03 | TLA+ statechart |
| L7 | Inference loop | Decoding, the MTP draft layer, prompt lookup, attention and DeltaNet state | R02, R04 | Lean (drafting changes nothing) |
| L8 | Communication | How the parts talk: CPU and GPU over PCIe, engine and server, server and Padlock, Padlock and the sandbox, the terminal app, the benchmark app | R07 | TLA+ (request, cancel, stop), schemas |
| L9 | Server and harness | Process life, memory guard, GPU lock, sessions, sandbox | `DESIGN.md`, `THREAT-MODEL.md` | TLA+, tests |
| L10 | Apps | The terminal app, the benchmark app | R10 | tests, screenshots, a critique by another model |

Planned research, second wave: R06 kernels, R07 communication, R08 guessing the
next experts early, R09 verification tools, R10 benchmark methods and existing
benchmark tools.

## Formal verification

Each tool covers the kind of claim it can check:

- **TLA+, checked by TLC, drawn as a statechart** (pstack `/statechart`).
  Anything with states and things happening at the same time: the CPU and GPU
  pipeline, loading and evicting experts while they are in use, the server's
  life, the GPU lock, unloading when idle, cancelling a request.
- **Lean 4.** The math claims. For example:
  - Greedy drafting with verification writes exactly what plain greedy
    decoding writes.
  - Splitting a layer's experts between CPU and GPU gives the same sum when
    the order of addition is kept, and if the order changes, exactly what can
    differ.
  - The expert cache never evicts an expert that is in use and never goes
    over its size.
  - The speed model (bytes divided by bandwidth) is stated exactly.
- **Bend.** A second implementation of each policy, written in a different
  shape, as Chalk does. The real code, the Lean reference and the Bend version
  run on the same generated cases and must agree.
- **Tests and measurement.** The token-identical check and the task evals.

**What a proof does not cover:** Lean proves the algorithm, not the CUDA code
that runs it. TLA+ checks a model of the code, not the code itself. That is
why the tests and measurements stay, and why a proof is never reported as a
speedup.

## Workstreams

| # | Workstream | State |
|---|---|---|
| W1 | Research: hardware (R01), MoE offloading papers (R02), engines and their code (R03), the model's architecture (R04), bytes per token from the model file (R05) | R01 to R04 written, being checked by a second model; R05 done, not yet checked |
| W2 | Measure the PC without the model (E15a), then where the time of one token goes (E15b, loads the model) | waiting on R01 |
| W3 | Which experts the router picks in real use, and how unevenly (E16, loads the model) | waiting on R03, R04 |
| W4 | Own server: Padlock starts `llama-server` itself, no Ollama. First use: llama.cpp's own expert cache (`--moe-cache-mib`, `--moe-cache-cpu-share`, merged 2026-10 and 2026-11, confirmed 2026-12-11) on this PC, as E17 | not started |
| W5 | Own engine: a fork of llama.cpp with the changes the measurements justify. The busiest-experts cache is already upstream, so the fork starts from what E17 shows is still missing (for example CPU and GPU working at the same time, cache behaviour under MTP drafting) | waiting on W2, W3, E17 |
| W6 | Probe, tune and profile ("Any PC" above), with a benchmark app as its window. It runs first on every new PC | not started |
| W7 | The terminal app (`padlock`), phases 1 to 4 in `PROGRESS.md` | after the first engine numbers (owner's call, 2026-12-11) |
| W8 | A paper, if a result turns out to be new. R02 decides whether there is a gap | not started |

## Where things live

| What | Where |
|---|---|
| Research reports | `docs/research/` (a report stays unpublished until verified) |
| Proposals | `docs/rfc/` |
| Schemas | `docs/diagrams/` |
| Statecharts | `docs/statecharts/` |
| Experiments and results | `docs/LAB-NOTEBOOK.md`, `bench/results/` |
| Reviews by other models | `docs/reviews/` |
| Where to pick up | `docs/PROGRESS.md` |
