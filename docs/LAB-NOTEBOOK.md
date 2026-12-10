# Lab notebook

Every experiment, in the order it was run. Each entry has the question, the
guess written **before** the run, the method, the numbers, and what was decided.
Raw data for every table is in `bench/results/` and `evals/results/`; any number
here can be re-derived with `python -m paddock report <file>` or
`python bench/analyze.py <file>`.

**Machine.** Ryzen 9 5900X (12 cores, 24 threads), 32 GB DDR4-3600, RTX 4070
12 GB (driver 610.88), Windows 11 Home, Ollama 0.40.21, Docker Desktop 29.1.3
on WSL 3.0.5.

**Model.** `orcarouter/Qwen4-35B-A3B-abliterated:mix-31g`, a 30.9 GB file.
56.4 billion stored parameters: 35B of model, a 20B n-gram lookup table, a 2B
draft head. About 3B are used per token.

## Method (read once)

**One thing changes at a time.** An experiment has "arms". Arms differ in one
setting. Everything else is pinned: same prompt, `temperature 0`, `seed 7`, a
fixed number of tokens to write (256), thinking off.

**What pinning does and does not give.** Inside an arm it works: every counted
trial of an arm wrote exactly the same text, in every experiment. I expected it
to make the *arms* write the same text as each other too. It did only in E01
(threads) and E08 (memory mapping). In E02, E04, E05, E06 and E09a every arm
wrote a different 256 tokens. Any setting that moves a layer between the GPU
and the CPU, or changes the draft depth, changes the last digits of the
arithmetic, and that is enough to tip a close choice between two words (E02b
and E02c look at this). So in those experiments the speeds are compared across
different texts of the same length. That matters most while drafting is on,
because drafting pays more on predictable text: part of a difference between
two arms can come from the text and not from the setting.

**The guess comes first.** Each experiment file states a hypothesis before it
runs. A result that only ever confirms what you already believed teaches
nothing; a guess that can fail does.

**Fresh server per block.** Each block of trials gets its own model server
process, started from nothing. No setting can leak from one arm into the next.

**The first request is never counted.** It loads the model and warms caches.
It is recorded as the load time only.

**Mirrored order.** Arms run A B C, then C B A. The PC drifts during a run (it
heats up, a background program wakes). Mirroring gives every arm one early and
one late block, so slow drift cannot favour whoever happened to go first.

**The decision rule, fixed in advance.** Cells show `median [lowest-highest]`
over the counted trials of an arm (6, unless a table says otherwise). Two arms
are called different **only if their ranges do not overlap**. With 6 trials
that is a blunt rule on purpose: it cannot be talked into a win.

**Manipulation check.** After each run I check the server's own log to confirm
the setting really arrived (for example that `num_thread = 8` became `-t 8` on
the model server's command line). An option the server silently ignores would
otherwise look like "no effect".

**Units.** "tok/s" is tokens per second. "Writing speed" is tokens generated
per second (the server's `eval_count / eval_duration`). "Reading speed" is
prompt tokens processed per second, counting only tokens that were not already
in the cache.

---

## E00. Is the box actually closed? (2026-12-09)

**Question.** Does the sandbox stop the things it claims to stop?

**Guess.** Yes for all, but a clean sweep would also be what a broken test
suite looks like, so a control is needed.

**Method.** `python -m paddock sandbox test` starts a box with the real flags
and runs 33 attacks through the same door the model uses (30 when this was
first written; three were added after the code review). Each attack prints
`BREACH` if it works. Then `python -m paddock sandbox control` runs 9 of the
same checks against a container started with a bare `docker run` (root, normal
network, no limits).

**Result.**

| Run | Outcome |
|---|---|
| Locked box | 33 of 33 attacks contained (`sandbox/escape-report.json`, run at 20:50) |
| Unlocked box (control) | 9 of 9 weaknesses detected (printed to the screen; the control does not save a file) |

On the unlocked box the checks saw: user id 0 (root), a real network card
(`eth0`), the internet reachable, DNS working, system files writable, the
helper file writable, no memory ceiling, and **the Ollama server on the host
answering from inside the container**.

**What it means.** The tests can fail, so their passing on the locked box is
evidence. The last control line is the most useful single fact here: Docker
Desktop forwards a container's requests to services on the Windows side, so a
container with normal networking can talk to the model server (and anything
else listening on the PC). `--network none` is what closes that.

Full list of attacks: `docs/THREAT-MODEL.md`. Raw results: `sandbox/escape-report.json`.

---

## Facts read from the model server's own log (2026-12-09)

Not an experiment, but everything after this depends on it. With
`OLLAMA_DEBUG=1` the private server logs how it loads the model. From
`bench/results/e01-threads-*.0-default.server.log`:

1. **Ollama runs this model through llama.cpp's `llama-server`**, with these
   flags: `-c 8192 -np 1 --spec-type draft-mtp --spec-draft-n-max 4 --flash-attn auto -b 512 -ub 512 --load-mode none`.
2. **The whole model needs 18,723 MiB of GPU memory. The card has 11,106 free.**
   So it cannot all go on the GPU.
3. **The server solves that itself, and well.** Its "fit" step tries layouts
   and settles on: the dense (attention) weights of all 42 layers on the GPU,
   plus the expert weights of 19 layers. The experts of the other 23 layers
   stay in system RAM. Result: 10,017 MiB used, 1,088 MiB left free. It aims
   to keep 1,024 MiB free.
4. **One layer's experts cost 364 MiB.** That is the "price" to compare other
   memory uses against.
5. **Context is cheap for this model:** 271 MiB at 8,192 tokens (160 MiB
   attention cache + 40 MiB index + 71 MiB fixed). Most layers use a kind of
   attention that does not store per-token state, so the cache grows slowly.
6. **The 11 GB n-gram table is not loaded.** The log says `lazy read enabled`
   and shows it as a memory-mapped buffer (10,986 MiB). Only the rows the text
   actually touches are read from the SSD.
7. **Flash attention is already on** (`Flash Attention enabled`), 12 threads is
   already the default, and the draft head runs at depth 4.

Why this matters for method: I had planned an experiment on "how many layers to
put on the GPU". The log shows the server already does a smarter split than a
single layer count can express, so that experiment was dropped and replaced by
the one knob that does control the split: how much GPU memory to leave free
(E05). Reading the log first saved a wasted experiment.

---

## E01. How many CPU threads? (2026-12-09)

**Question.** More than half of the expert weights sit in system RAM, so the
CPU does real work. How many threads should it use?

**Guess.** Best near 12 (the physical cores). 24 is slower, 6 is slower.
Ollama's default is close to the best.

**Result** (`bench/results/e01-threads-20261209-194311.jsonl`, writing speed in tok/s):

| Arm | Trials | Median [range] | vs default |
|---|---|---|---|
| default (= 12) | 6 | 37.3 [32.3-39.2] | |
| 6 threads | 6 | 37.3 [36.4-38.2] | 0% |
| 8 threads | 6 | 39.9 [39.1-40.4] | +7% |
| 12 threads | 6 | 38.9 [37.6-39.6] | +4% |
| 16 threads | 6 | 39.7 [39.4-40.6] | +6% |
| 24 threads | 3 | 37.2 [37.1-38.4] | 0% |

Every arm wrote the same text. Manipulation check passed: each arm's server
log shows the matching `-t N`. One block of the 24-thread arm failed to load
(see below), so that arm has 3 trials.

**The honest reading: no setting wins.** Two things in this table matter more
than the thread counts.

*An accidental A/A test.* "default" and "12 threads" are the **same setting**
(the log shows the default is 12). They should give the same number. They give
37.3 and 38.9. That 4% gap between two identical arms is the size of the noise
in this experiment. Every difference in the table is about that size, so none
of them can be trusted.

*I caused the noise.* The default arm's second block ran at 32-37 tok/s
against 38-39 in its first block. At that moment I was running analysis
scripts and starting a reviewer on the same PC. The model uses 12 threads on a
12-core CPU, so anything else that wants a core slows it down. From this point
on nothing else runs during trials, and the settings that matter are confirmed
in a quiet run at the end (E09).

**Decision.** Keep the default. Thread count is not where the speed is.

**Why the CPU matters so little.** Each layer has 256 experts and a token uses
8 of them, each small. The CPU's share of the work per token is light, so
adding threads does not help and removing a few does not hurt.

**A failure worth recording.** One model load crashed with
`CUDA error: shared object initialization failed` inside the model server.
One in seven loads at that point. The experiment recorded it and went on,
which is the point of treating a failed arm as data, but it lost a block.
The benchmark runner now waits for the previous server's GPU memory to be
returned before starting the next one, and retries a failed block once. The
agent loop already retried a failed model call once.

**Later sightings.** The same crash came back all evening: 20 of 104 model
loads. It has its own section near the end ("Load crashes"), and it led to the
most important finding in this notebook (E11).

---

## E02. How deep should the draft head guess? (2026-12-09)

**Background.** This model carries a small second network, the "draft head".
While the big model works out one token, the draft head guesses the next few.
The big model then checks all the guesses in one pass. Every guess that is
right is a token that cost almost nothing; a wrong guess and everything after
it is thrown away. The setting is how many tokens to guess per step. This
Ollama build ships with 4.

**Question.** Which depth is fastest: 0 (off), 1, 2, 3 or 4?

**Guess.** 2 is fastest and 4 is slower than 2 (the model's own guide says so).
Off is slowest. The text is the same at every depth, because a wrong guess is
thrown away.

**Result.** Writing speed in tok/s, 6 trials per arm, two different prompts.

| Depth | Prose (essay) | vs shipped | Code | vs shipped |
|---|---|---|---|---|
| 0 (off) | 45.0 [42.1-48.0] | +18% | 47.3 [46.1-48.2] | +2% |
| 1 | 51.5 [46.7-52.1] | +35% | 57.0 [54.5-58.7] | +23% |
| **2** | **50.8 [49.0-51.7]** | **+33%** | **59.4 [57.6-60.5]** | **+28%** |
| 3 | 42.1 [40.9-43.2] | +10% | 54.5 [53.8-55.7] | +18% |
| 4 (shipped) | 38.2 [37.1-38.8] | | 46.3 [45.3-47.4] | |

Files: `bench/results/e02-draft-prose-20261209-195309.jsonl`,
`bench/results/e02-draft-code-20261209-200112.jsonl`. Manipulation check
passed: each arm's server log shows `--spec-draft-n-max N`, and the depth-0 log
has no draft flags at all.

**What held and what did not.**

- *Held:* 2 beats 4, on both prompts, with ranges far apart.
- *Stronger than guessed:* on prose the shipped setting is slower than turning
  drafting **off** (38.2 against 45.0, ranges do not overlap). The default
  costs speed on this PC.
- *Wrong:* "off is slowest". Off beats depth 3 and 4 on prose.
- *Wrong:* "the text is the same at every depth". Each depth wrote its own
  text. See E02b.
- *Not decided:* 1 against 2. On prose their ranges overlap. On code 2 is
  ahead, and only just (57.6 is the lowest of depth 2; 58.7 is the highest of
  depth 1).

**Why depth 4 loses: the server's own counters.** The model server logs how
often the guess at each position was accepted:

| Position of the guess | Prose | Code |
|---|---|---|
| 1st | 75% | 95-97% |
| 2nd | 36% | 52-61% |
| 3rd | 5% | 14% |
| 4th | 0% | 2% |

(For prose the log lists only three positions. They account for all 548
accepted tokens, so no fourth guess was accepted.) The first guess is usually
right, the second is a coin flip, the third and fourth almost never survive. At depth 4 on prose the draft head produced 1,864
tokens to get 548 accepted (29%). At depth 2 it produced 964 to get 536 (56%).
The same number of useful tokens for half the guessing.

A wasted guess is paid for twice. The draft head spends time making it (about
1.0 s per request at depth 4 against 0.5 s at depth 2). Then the big model
spends time checking it, and for this model checking is not free: 23 of its 42
layers keep their expert weights in system RAM, so every extra token in the
checking pass is extra CPU work.

Code is more predictable than prose (closing brackets, repeated names), so
every position is accepted more often and drafting pays more: +26% over "off"
for code, +13% for prose.

**Decision.** `draft_num_predict = 2`, subject to the quality checks in E02b,
E02c and the task evals. From E04 on, every experiment runs at depth 2, so
later settings are measured in the configuration that will actually be used.

---

## E02b. Does the draft depth change what is written? (2026-12-09)

**Why this was run.** E02 kept a fingerprint of every output. Within one depth
every trial gave the same text. Between depths the fingerprints differed. That
contradicted the guess, and a speed setting that changes the output must be
looked at before it is adopted.

**Question.** Where do the texts part ways: from the first word, or after a
long shared start?

**Guess (written after seeing the fingerprints, before seeing the texts).**
After a long shared start. Checking several tokens in one pass changes the
rounding of the arithmetic slightly; where two candidate tokens are almost
tied, that can flip the choice, and from there the texts differ.

**Method.** Same prompt, temperature 0, depths 0, 2 and 4, with the text saved
(`bench/results/e02b-draft-text-20261209-201346.jsonl`). Four runs per depth,
across two fresh server starts.

**Result.**

| Comparison | Identical for the first |
|---|---|
| depth 0 vs depth 2 | 36 characters (about 9 tokens) |
| depth 0 vs depth 4 | 36 characters |
| depth 2 vs depth 4 | 126 characters |

All three open with `# How a CPU Executes a Program: A De`. Then depth 0 writes
`ep Technical Explanation` and the other two write `tailed Technical
Explanation`. Each depth gave the identical text on all four of its runs.

**What held and what did not.** The guess was wrong about "long": the texts
part after nine tokens. What the data does show:

- For a fixed depth the output is repeatable, also across server restarts.
- Changing the depth changes the output early.
- Both continuations read as equally sensible ("A Deep Technical Explanation",
  "A Detailed Technical Explanation").

What it cannot show is *why* they part, and that decides whether it matters.
If the two candidates were nearly tied, this is rounding and harmless. If one
was clearly ahead and drafting picked the other, drafting is changing the
model's choices. E02c asks the server for the probabilities at that position.
Whatever E02c says, the task evals are the real test: a speed setting is only
adopted if the model solves as many tasks with it as without.

---

## E02c. Was the fork a close call? (2026-12-09; controls run 2026-12-10)

**Question.** At the token where the texts part, how far apart were the
model's top two candidates? And before that token, where every depth has read
exactly the same text, does the depth change the probabilities themselves?

**Guess.** A close call at the fork (rounding decides between two near-equal
candidates), and probabilities that agree to a fraction of a point before it.

**Method.** `python bench/neartie.py` asks the server for the probability of
its top four candidates at each of the first 48 tokens, at depths 0, 2 and 4.
Raw data: `bench/results/e02c-neartie-20261209-205134.json`.

**Result.** The texts part at token 10. With drafting off the candidates there were:

| Candidate | Depth 0 | Depth 2 | Depth 4 |
|---|---|---|---|
| ` Deep` | **33.4%** | 30.5% | 22.8% |
| ` Detailed` | 32.3% | **30.6%** | **33.7%** |
| ` Technical` | 14.4% | 15.0% | 17.3% |

(Bold is what each depth wrote.) The largest change in any candidate's
probability at each of the first ten positions. Up to there all three runs had
read exactly the same text: they wrote the same nine tokens and parted at the
tenth.

| Position | Token | Top candidate at depth 0 | Largest shift, depth 2 | Largest shift, depth 4 |
|---|---|---|---|---|
| 1 | `#` | 59.4% | 1.4 points | 1.4 |
| 2 to 7 | ` How a CPU Executes a Program` | 98.9 to 100% | 0.2 or less | 0.5 or less |
| 8 | `:` | 87.8% | 1.6 | 3.5 |
| 9 | ` A` | 59.3% | 7.2 | 4.4 |
| 10 | (the fork) | 33.4% | 2.9 | 10.6 |

**What held and what did not.**

- *Held:* the fork was a close call. The top two were 1.1 points apart, the
  closest call in the whole 48 tokens together with one other position. A
  change in the last digits is enough to flip it.
- *Did not hold:* "probabilities agree to a fraction of a point". Where the
  model is sure (positions 2 to 7), they do. Where it is undecided, the depth
  moves a candidate by up to 7 points (depth 2) or 11 points (depth 4). That is
  more than I expected from rounding alone.

**What is not known.** Whether shifts of that size are what rounding looks
like on this model, or whether drafting changes the model's preferences. There
is a known reason for *some* shift: with drafting on, the draft head takes GPU
memory and one more layer's experts run on the CPU (22 layers on the CPU with
drafting off, 23 with it on, from the server logs), so part of the arithmetic
is done by a different device. The script now has two control arms to measure
that directly: the same settings a second time, and drafting off with one
layer moved the other way. **The controls were not run** (see E11 for why all
model runs stopped). Until they are, the honest reading is:

- the shipped depth 4 moves the probabilities at least as much as depth 2
  does (one prompt, ten positions: weak evidence), so depth 2 is not a step
  further away from the undrafted model than what Ollama already ships;
- whether drafting at any depth costs capability is a question only the task
  evals can answer, and they have not been run either.

### The controls (2026-12-10)

Everything above this line was written on 2026-12-09 and is left as it was.

**Guess, written in the script before the controls ran.** "The repeat shifts
nothing, the margin control shifts well under one percentage point, and
drafting shifts several points. So drafting changes what the model prefers."

**Result** (`bench/results/e02c-neartie-20261210-003340.json`; five model
loads, none crashed). Each arm against drafting off:

| Arm | Wrote the same tokens until | Largest shift, positions 1 to 10 | Positions shifted by more than 1 point |
|---|---|---|---|
| depth 2 | token 10 | 7.2 points | 4 |
| depth 4 | token 10 | 10.6 points | 4 |
| drafting off, a second time | the end (all 48) | 0.0 points | 0 |
| drafting off, one more layer on the GPU | token 10 | 8.2 points | 4 |

Check that the settings arrived, from each arm's server log: 22 layers have
their experts on the CPU with drafting off (both times), 21 in the margin
control, 23 with drafting at either depth. (23 is what the server settles on
in the two drafting logs. Its first estimate there is 24.)

**What held.** The repeat. The same settings on a fresh server gave the same
48 tokens with the same probabilities. Nothing in this table is noise between
runs.

**What failed.** The margin control, and with it my conclusion. That arm has
drafting off and the same algorithm as the baseline. The only difference is
that one layer's experts are computed by the GPU instead of the CPU. It moved
a probability by 8.2 points and tipped the close call at token 10 the same
way drafting does (it wrote ` Detailed`). That is as much as depth 2 (7.2)
and close to depth 4 (10.6). A change that cannot alter what the model
prefers moves the numbers as far as drafting does, so these shifts are not
evidence that drafting changes the model's preferences. The drafting arms
also contain the same kind of change: they run one more layer on the CPU.

**What it means.** On this model, where it is undecided between two words,
moving one layer between the CPU and the GPU is enough to move a candidate by
several points. Drafting at depth 2 cannot be told apart from that. Depth 4
shifted a little more (10.6 against 8.2), but this is one prompt and ten
positions, which is too little to call a difference.

**What is still not known.** Why a change of device moves a probability by 8
points. I expected rounding to be far smaller than that and did not find the
cause. And whether any of this costs capability, which only the task evals
can answer.

---

## E03. What does a changing prompt start cost? (2026-12-09)

**Background.** The model server keeps its internal state for the text it has
already read (the "KV cache"). If the next request begins with exactly the same
text, the server skips that part and reads only what is new. One changed
character near the start, and everything after it must be read again.

**Question.** How much does it cost when a harness puts something that changes
(a clock, a counter) at the start of the prompt?

**Guess.** With a fixed start the wait before the first word stays flat as the
conversation grows. With a changing start it grows with every turn.

**Method.** A six-turn conversation that grows by about 560 tokens per turn.
Arm A: fixed system prompt. Arm B: the system prompt starts with a number that
changes on every request. Planned: 3 conversations per block (the first is the
warm-up), 2 blocks per arm.

**What actually ran: less than planned.** One block per arm. The fixed start
has 2 counted conversations. The changing start has 1: its first load crashed,
the retry ran the warm-up and one conversation, and then the run ended with no
error message. The two mirrored blocks never ran. I did not see this on the
evening, because the table printed normally and did not say how many
conversations stood behind each row. A checker working from the raw file found
it. I could not reconstruct why the run ended; it ended at 20:11:55, under two
minutes after Windows deleted the shadow copies for lack of memory (E11). The benchmark
runner now says so when it ends before every planned block has run, and every
table now prints how many conversations stand behind a row and an `UNEVEN DATA`
line when the arms do not stand on the same amount of data.

**Result** (`bench/results/e03-prefix-cache-20261209-200854.jsonl`):

| Turn | Prompt tokens | Fixed start: cached | wait (s) | Changing start: cached | wait (s) |
|---|---|---|---|---|---|
| 1 | 610 | 606 | 0.1 | 0 | 1.6 |
| 2 | 1,206 | 606 | 0.9 | 0 | 2.7 |
| 3 | 1,761 | 1,202 | 0.8 | 0 | 3.8 |
| 4 | 2,319 | 1,757 | 0.8 | 0 | 4.4 |
| 5 | 2,822 | 2,315 | 0.6 | 0 | 5.5 |
| 6 | 3,279 | 2,827 | 0.6 | 0 | 6.1 |

The changing-start prompts are 23 tokens longer (the changing text itself).
On the fixed start the two conversations agree within 0.04 s on every turn.
The changing start is one conversation, so it has no range to show.

**What it means.** The guess held, and the part that makes it certain is not
the timing. It is the "cached" columns, which are the server's own count: with
a changing start not one token was reused on any turn. The timing is thin (one
conversation against two), but the gap is ten to one by turn 6. With a fixed
start the wait is the cost of the new part only, about 0.6 to 0.9 s whatever
the length of the history. With a changing start the whole history is read
again on every turn, here at 400 to 550 tokens per second.

Scale that to a real run. At 12,000 tokens of history a full re-read takes
between 12 s (at the 1,013 tok/s that E07 measured) and 24 s (at the 500 tok/s
seen here), on every turn, against under 1 s. Forty turns at that size are
about half a minute of waiting with a fixed start and 8 to 16 minutes with a
changing one. Nothing else in this notebook is worth as much, and it costs
nothing: it is a rule about how the harness builds its prompt.

**What the harness does because of this.**

- The system prompt has no clock, no run id, nothing that changes.
- The tool list is built once and never reordered.
- History is only ever added to at the end.
- When old history must be cut (the window is full), it is cut in one big step
  down to half the window, not a little every turn, because every cut costs one
  full re-read.
- A unit test (`test_history_only_grows_at_the_end`) fails if any request does
  not begin with the previous request, byte for byte.

The first real run confirmed it outside the benchmark: turn 2 had 1,441 prompt
tokens with 1,418 cached, turn 3 had 1,501 with 1,474 cached.

---

## E04. What does a bigger context window cost? (2026-12-09)

**Question.** The context window is how much text the model can see at once.
An agent wants a big one. What does it cost in writing speed?

**Guess.** "Little. This model needs about 200 MiB of GPU memory per 8,192
tokens of context, and one layer's experts take 364 MiB. So 32,768 tokens
should push about 2 of the 19 expert layers off the GPU: a few percent slower,
not more."

**Result** (`bench/results/e04-context-20261209-201756.jsonl`, draft depth 2):

| Context | Cache on the GPU | Layers with experts on the CPU | Writing speed | Trials |
|---|---|---|---|---|
| 8,192 | 200 MiB | 23 of 42 | 51.6 [49.7-52.4] | 6 |
| 16,384 | 400 MiB | 24 | 48.1 [47.1-49.5] | 3 |
| 32,768 | 800 MiB | 25 | 46.2 [45.8-46.9] | 6 |
| 65,536 | 1,600 MiB | 27 | 40.3 [40.2-40.6] | 3 |

Manipulation check passed (`-c N` on each server's command line). The cache
sizes and the layer counts are the server's own figures from its log. Two arms
have 3 trials: each lost a block to the load crash twice in a row (see "Load
crashes").

**What held and what did not.** The mechanism held exactly: 32,768 tokens
pushed 2 layers off the GPU, as predicted from the log. The size was wrong.
Two layers cost 10%, not "a few percent", and 65,536 costs 22%. So one layer's
experts moving to the CPU costs about 5% of writing speed here.

**Decision.** The default window is 32,768 tokens. Reasons, in order:

1. The window is a capability setting, and the brief is not to limit the
   model. At 8,192 the harness has to cut old history after about 6,000
   tokens. One file read can be 2,000. Every cut loses detail and costs a full
   re-read (E03).
2. 32,768 costs 10% of writing speed against the smallest window. 65,536 costs
   22% and holds 1,600 MiB of GPU memory for text that most tasks never reach.
3. It is one line in a config file (`num_ctx`) for a task that needs more.

---

## E05. Can the model use the GPU memory the server keeps free? (2026-12-09)

**Question.** The server leaves 1,024 MiB of GPU memory unused as a safety
margin. Is the model faster if it may use more of it?

**Guess.** "Slightly. Every 364 MiB of margin given up moves one more layer's
experts onto the GPU. Going from 1,024 to 256 should add 2 layers and a few
percent. Below roughly 300 MiB free the driver may start borrowing system RAM
for the GPU, and then speed drops sharply."

**Result** (`bench/results/e05-vram-margin-20261209-202558.jsonl`, 8,192 context):

| Margin | Layers with experts on the CPU | Writing speed | GPU memory in use (whole card) |
|---|---|---|---|
| 1,024 MiB (shipped) | 23 | 50.5 [49.7-52.0] | 11,304 of 12,282 MiB |
| 640 MiB | 22 | 51.0 [50.2-52.1] | 11,676 MiB |
| 256 MiB | 21 | 53.1 [52.3-54.3] | **reading broke** |

Manipulation check passed (`free memory target of N MiB` in each log).

**What held and what did not.** The layer counts held exactly (one layer per
364 MiB). The speed gain held: +5% at 256 MiB, and by the rule it is real
(52.3 is above 52.0). 640 MiB cannot be told apart from the default. The
"speed drops sharply" part did not happen at 256.

**What did happen at 256 is the reason not to use it.** `nvidia-smi`, the
tool that reports GPU memory, returned about 17,592,181,862,148 MiB "in use"
for every sample of that arm (the last three digits ran from 134 to 156).
Taken apart, each of those readings is a fixed huge constant (2^44 - 2^22)
plus a number between 12,022 and 12,044. That smaller number is what you would
expect to be really in use: the card has 12,282 MiB and the margin was 256. So
the meter showed the true figure with a wrapped-around constant on top, which
is what an overflow somewhere in the driver's bookkeeping looks like. That
reading of it is mine; I did not find it documented. The model still ran. But:

- the harness's watchdog and its "is the GPU free again?" check both read that
  meter, and a broken meter is a blind watchdog;
- (since the fourth review the watchdog treats such a reading as "cannot see
  the GPU" and stops the run after five of them, so this arm can only be
  repeated with `guard.require_gpu_reading = false`);
- nothing was left for anything else that wants GPU memory (a browser tab, a
  video call, the other agent's tools), and what Windows does then is to move
  GPU memory into system RAM, which is the slow path the guess warned about.

**Decision.** Keep the shipped 1,024 MiB. A 5% gain is not worth running the
card with a broken meter on a PC that is also used for other things. This is
the one place where the fastest setting was turned down for safety.

---

## E06. Should the attention cache be stored in fewer bits? (2026-12-09)

**Question.** The cache from E03 is stored as 16-bit numbers. Storing it in 8
or 4 bits makes it smaller. Does that make room for more of the model on the GPU?

**Guess.** "Barely. The cache is small for this model (about 800 MiB at 32,768
tokens), so halving it frees about one layer's worth. Expect no measurable
speed change."

**Result** (`bench/results/e06-kv-type-20261209-203804.jsonl`, 32,768 context):

| Cache precision | Layers with experts on the CPU | Writing speed | vs 16-bit |
|---|---|---|---|
| 16-bit (shipped) | 25 | 47.8 [46.7-48.2] | |
| 8-bit | 24 | 50.4 [48.4-51.2] | +6% |
| 4-bit | 23 | 53.0 [51.4-53.4] | +11% |

Manipulation check passed (`--cache-type-k` and `--cache-type-v` in each log).

**What held and what did not.** "About one layer's worth" held. "No measurable
speed change" was wrong: each layer won back is worth 5 to 6%, about the same
price as in E04, and the ranges do not overlap.

**Decision.** Not adopted, on purpose. This setting is different in kind from
the others. Thread count changes nothing in the arithmetic (E01: every arm
wrote the same text). Batch size and memory margin move a layer between the GPU
and the CPU. That changes the last digits and can tip a close choice between
two words (in E05 and E09a each arm wrote its own text), but no information is
thrown away. Cache precision throws information away on purpose: the model
reads its own earlier work back with half or a quarter of the bits, and the
errors grow with the length of the conversation, which is exactly where an
agent lives. The line between "last digits" and "lossy" is a judgement of mine,
and neither side of it has been checked against the task evals yet. The
brief is "fast without limiting its capabilities", and four eval tasks are far
too coarse an instrument to prove that a lossy setting is harmless. So the
default stays lossless, and the 8-bit cache is recorded here as a measured +6%
that can be switched on (`OLLAMA_KV_CACHE_TYPE = "q8_0"` under
`[model.server_env]`) by someone who has a way to measure quality on their own
tasks.

---

## E07. Does a bigger batch make the model read faster? (2026-12-09)

**Background.** The server reads a prompt in chunks. The chunk size is the
"batch size". Ollama ships 512.

**Question.** Does a bigger batch make the model read a long prompt faster?

**Guess.** "Yes, up to a point: 1,024 or 2,048 beats the default 512 for
reading, and writing speed does not change."

**Method.** A 3,152-token prompt whose first token changes on every request,
so nothing can be reused from the cache and every token is really read.

**Result** (`bench/results/e07-batch-20261209-203113.jsonl`, 16,384 context):

| Batch | Reading speed (tok/s) | Wait before the first word | Layers with experts on the CPU | Trials |
|---|---|---|---|---|
| 256 | 648 [647-651] | 4.9 s | 23 | 6 |
| 512 (shipped) | 1,013 [1,012-1,017] | 3.2 s | 24 | 3 |
| 1,024 | 1,427 [1,424-1,430] | 2.3 s | 24 | 6 |
| 2,048 | 1,883 [1,860-1,899] | 1.8 s | 25 | 6 |

Manipulation check passed (`-b N -ub N` in each log). The shipped arm has 3
trials (a block lost to the load crash twice in a row).

**What held and what did not.** Reading speed held, and more strongly than
guessed: there is no "up to a point" inside the tested range. 2,048 reads 86%
faster than the shipped 512, and the ranges are nowhere near each other.

"Writing speed does not change" could not be judged here, because each trial
wrote only 32 tokens (the ranges run from 44 to 61 tok/s). The log says it
cannot be entirely true: the bigger batch needs a bigger work buffer on the
GPU, and at 2,048 that buffer pushed one more layer's experts to the CPU.
E09 measures the writing cost properly.

**Why a bigger batch reads faster (my explanation, not measured).** Every
chunk is one trip through all 42 layers, and for the layers whose experts sit
in system RAM each trip crosses from the GPU to the CPU and back. Fewer,
bigger chunks mean fewer crossings and fuller use of the GPU on each one.

---

## E08. Should the model file be memory-mapped? (2026-12-09)

**Background.** "Memory-mapping" means the operating system treats the model
file on disk as if it were already in RAM and fetches pieces when they are
touched. Ollama turns it off on Windows with an NVIDIA card.

**Question.** Is that the right call here?

**Guess.** None. "Unknown, so no direction is predicted." Record load time,
free RAM and speed.

**Result** (`bench/results/e08-mmap-20261209-204252.jsonl`, 8,192 context):

| Setting | Writing speed | Load time | Free RAM while loaded | GPU memory in use |
|---|---|---|---|---|
| off (shipped) | 53.1 [52.4-53.6] | 17.4 s | 9,377 MB | 11,255 MiB |
| on | 52.6 [51.7-53.0] | 17.6 s | 3,252 MB | 11,255 MiB |

Manipulation check passed (the shipped arm has `--load-mode none` on the
server's command line; the other arm does not).

**What it means.** Same speed, same load time, same GPU use, and about
6,100 MB less free RAM with mapping on. Free RAM is a safety resource on this PC (the
watchdog ends a run when it gets low), so the shipped setting is the right one.

**Decision.** Keep it off.

---

## The price list (what E04 to E08 have in common)

Five experiments, one mechanism. The model does not fit on the GPU, so the
server puts as many layers' experts there as it can and leaves the rest in
system RAM. **GPU memory is the currency.** Whatever else is given GPU memory
pushes experts off the card, and every layer pushed off costs writing speed.

| What you buy | What it costs in GPU memory | Layers pushed to the CPU |
|---|---|---|
| Context 8,192 to 16,384 | 200 MiB | 1 |
| Context 8,192 to 32,768 | 600 MiB | 2 |
| Context 8,192 to 65,536 | 1,400 MiB | 4 |
| Drafting on (any depth) | the draft head and its cache | 1 |
| Batch 512 to 2,048 | a bigger work buffer | 1 |
| 8-bit cache at 32,768 | gives back 375 MiB | 1 fewer |
| 4-bit cache at 32,768 | gives back 575 MiB | 2 fewer |
| Margin 1,024 to 256 MiB | gives back 768 MiB | 2 fewer |

One layer is worth about 3 to 5% of writing speed (E04: 10% for 2 layers and
22% for 4. E05: 5% for 2. E06: 5% each).

This table is the most reusable thing in the notebook. For any future setting
the question is "how much GPU memory does it take, and is what I get worth
that many layers?". The server's log answers the first half before anything is
run: look for the line `N layers (M overflowing)`.

**A caution about comparing across experiments.** Three experiments contain an
arm with identical settings (8,192 context, draft depth 2, everything else
shipped): E04 measured 51.6 [49.7-52.4], E05 50.5 [49.7-52.0], E08 53.1
[52.4-53.6]. E05 and E08 do not even overlap. So the PC drifts by about 5%
over half an hour, for reasons I did not find. Inside one experiment the
mirrored order cancels that drift. Between experiments nothing does. Only
compare arms that ran in the same experiment.

---

## E09. Confirmation at the settings that will be used (2026-12-09; second half finished 2026-12-10)

**Why.** E02 and E07 were run at small context sizes, in separate experiments,
partly while I was using the PC. This repeats the settings that matter side by
side, at 32,768 context, 8 trials per arm, mirrored order. During E09a I ran
no tests, containers or other model work. I did read files and run a few
short text-editing scripts.

### E09a. Writing speed (complete)

**Guess.** "Draft depth 2 writes about 30 percent faster than the shipped
depth 4. A bigger batch size costs a little writing speed, a few percent at most."

**Result** (`bench/results/e09a-confirm-writing-20261209-205404.jsonl`):

| Arm | Writing speed | vs shipped | Lowest free RAM seen |
|---|---|---|---|
| shipped (depth 4, batch 512) | 34.7 [34.4-35.5] | | 7,990 MB |
| depth 2 | 47.3 [46.4-47.8] | **+36%** | 8,081 MB |
| depth 2, batch 1,024 | 46.2 [45.5-46.9] | +33% | 7,793 MB |
| depth 2, batch 2,048 | 46.1 [45.9-46.6] | +33% | 7,171 MB |

Four of the twelve model loads crashed and were retried; no block was lost.

The guess held. Depth 2 is 36% faster than what Ollama ships, with ranges far
apart. The bigger batches cost about 2%, which the rule cannot tell from no
cost at all (their ranges overlap the depth-2 arm's).

### E09b. Reading speed (first try stopped after 3 of 8 blocks; run in full 2026-12-10)

**Guess.** "Batch 2,048 reads about 1.9 times as fast as the shipped 512.
Draft depth does not change reading speed."

**What was measured before it was stopped**
(`bench/results/e09b-confirm-reading-20261209-210331.jsonl`, one block of 4
trials per arm, 3,152-token prompt):

| Arm | Reading speed (tok/s) |
|---|---|
| shipped (depth 4, batch 512) | 983 [976-988] |
| depth 2 | 985 [982-986] |
| depth 2, batch 1,024 | 1,378 [1,375-1,390] |
| depth 2, batch 2,048 | not run |

**This table is incomplete and must be read that way.** Each arm has one block
instead of two, so the mirrored order that cancels drift never happened, and
the 2,048 arm is missing. What it does show agrees with the complete E07: draft
depth makes no difference to reading, and batch 1,024 reads 40% faster than 512.

One more thing is visible in every block: the first request after a load reads
at about half speed (498, 501 and 563 tok/s against 976 to 1,390 afterwards).
That first request is the warm-up and is never counted, but it means the first
turn of every real run reads slowly. I did not find out why. It may also be
part of why E03 read at only 400 to 550 tok/s; that is a guess.

**Why it stopped.** Claude Code, the program I run in, ended the benchmark at
about 21:06 because the PC was critically low on memory. It was not restarted.
The next two sections are what I found when I looked into it.

**Run in full on 2026-12-10**
(`bench/results/e09b-confirm-reading-20261210-003753.jsonl`; all 8 blocks, 8
counted trials per arm, mirrored order, 3,150-token prompt by the server's
count, which is two fewer than on 2026-12-09, and 32,768 context).
None of the 8 loads failed. The PC was not left completely alone as the
experiment file asks: while it ran I read source files, wrote one new source
file and ran four short status commands. No tests, containers or other model
work.

| Arm | Reading speed (tok/s) | vs shipped | Wait before the first word | Free RAM (median) |
|---|---|---|---|---|
| shipped (depth 4, batch 512) | 966 [959-974] | | 3.4 s | 7,566 MB |
| depth 2 | 969 [954-973] | same | 3.4 s | 7,614 MB |
| depth 2, batch 1,024 | 1,356 [1,348-1,362] | **+40%** | 2.4 s | 7,272 MB |
| depth 2, batch 2,048 | 1,810 [1,779-1,821] | **+87%** | 1.8 s | 6,675 MB |

Both guesses held. Draft depth does not change reading speed (the first two
ranges overlap almost completely). Batch 2,048 reads 1.87 times as fast as
the shipped 512, against a guess of "about 1.9 times". The three batch sizes
are far apart, with ranges that do not come near each other.

What the bigger batch costs in RAM, from the last column: about 300 MB for
1,024 and about 900 MB for 2,048. That agrees with E07.

The half-speed first request showed up again in every block: 480 to 632
tok/s on the first request after a load, against 954 to 1,821 afterwards.
Still not explained.

The writing speeds this run printed are not in the table. Each trial wrote
only 32 tokens, which is too few to time writing; E09a is the measurement of
writing speed.

---

## Load crashes (all evening)

**What happens.** The model server (`llama-server`, the program Ollama starts
to run the model) dies during its first GPU computation after loading, with
`CUDA error: shared object initialization failed`. The next try usually works.

**How often.** 20 of 104 loads (19%). Windows' own crash records for the
evening list exactly the same 20, to the second.

| Experiment | Started | Loads | Crashed |
|---|---|---|---|
| E01 threads | 19:43 | 12 | 1 |
| E02 prose, E02 code | 19:53 | 20 | 0 |
| E03 prefix cache | 20:08 | 3 | 1 |
| E02b draft text | 20:13 | 7 | 1 |
| E04 context | 20:17 | 12 | 6 |
| E05 memory margin | 20:25 | 7 | 1 |
| E07 batch | 20:31 | 11 | 4 |
| E06 cache precision, E08 mapping | 20:38 | 10 | 0 |
| first real run, E02c | 20:50 | 4 | 0 |
| E09a | 20:54 | 12 | 4 |
| E09b | 21:03 | 6 | 2 |

They come in bursts: none in the 20 loads of E02, then 6 in the 12 loads of E04.

**What was ruled out, and how.**

| Idea | Test | Outcome |
|---|---|---|
| The previous server had not yet given its GPU memory back | The benchmark waits for it and records the wait | Ruled out: the wait was 0.0 to 0.1 s before crashed loads |
| My own activity on the PC disturbs the load | I ran nothing at all from 20:27 to 20:46 | Ruled out: 4 of the 11 loads of E07 crashed inside that window |
| One particular setting crashes | Compare arms | Ruled out: the shipped settings crash too |
| Too little GPU memory is free because of other programs | GPU memory used by other programs at the start of each experiment | Not supported: 880 MiB before E09a (4 crashes) and 1,415 MiB before E02 (none) |
| The PC runs out of virtual memory during the load | Windows' event log and the crash dumps (E11) | Supported for the first two crashes, open for the rest |

**The night after (2026-12-10), with the 40,000 MB page file.** 45 model
servers were started: 13 in the benchmarks (E02c controls, E09b), 30 in
runs up to the end of the task evals (E13), 2 in the chat tests (E14). None
of the 45 server logs holds a `CUDA error` line. 0 of 45 against 20 of 104
is a large difference, and it fits the last row of the table above. It is
not proof of it: this was not an experiment. Other things differed that
night too (Windows had been restarted at 00:02, and two background
programs were closed), and the crashes of the evening before came in
bursts.

**What the harness does about it.** A failed load is tried again (up to four
tries in a run, three per block in a benchmark), the failure is kept in the
data, and a new try only starts once the memory of the failed one is back.

**A side effect to know about.** Windows wrote a 248 MB crash dump for each
crash into `%LOCALAPPDATA%\CrashDumps`. It keeps the newest ten, so 2.6 GB (2,477 MiB) of
`llama-server.exe.*.dmp` files were there. They were the evidence for E11,
so I left them until the owner decided. On 2026-12-10 he said to remove
them and I deleted the ten files. The numbers E11 takes from them were
recomputed by another model while the files existed (review B). They
cannot be recomputed again.

---

## E11. What loading this model does to the PC's memory (2026-12-09)

Not planned. It is the investigation of why the benchmark was stopped, and it
is the most important result in this notebook, because it is about the PC and
not about speed. Nothing was run for it: every number comes from records that
already existed.

**Two kinds of "memory" (needed to read the rest).**

- *RAM in use.* What programs are actually using right now. The PC has 32,653 MB.
- *Committed memory.* What Windows has **promised** to programs, used or not.
  Windows only promises what it could deliver in the worst case, so the limit
  is RAM plus the page file (a file on the disk that stands in for RAM). When
  the promises reach the limit, the next program that asks for memory is
  refused. Any program, not only the one that asked for too much. Windows can
  enlarge the page file when this happens, but that takes time, and while it
  does, requests are refused.

A GPU model is a special case. As far as I can tell from the numbers below,
Windows makes the program commit system memory for what it puts on the
graphics card as well, so its commit is about twice the RAM it uses.

**Source 1: the crash dumps.** Each dump records the state of the crashed
program and of the whole PC at that moment. From the ten that still exist
(read with a few lines of Python; the layout is Microsoft's documented minidump format):

| At the moment of the crash | Value |
|---|---|
| Model server, RAM in use | 9,700 to 10,200 MB |
| Model server, committed | 21,600 MB (16,384 context) to 22,600 MB (32,768 context) |
| Whole PC, committed | 46,700 to 47,700 MB |
| Whole PC, commit limit at that moment | 58,500 to 60,300 MB |
| Whole PC, RAM still available | 8,100 to 8,800 MB |

For comparison, ten minutes after everything was stopped: 24,800 MB committed,
limit 42,400 MB, 17,600 MB of room, 19,200 MB of RAM available.

Read those two together. The model commits about 22,600 MB. With nothing of
mine running the PC has 17,600 MB of room. **The model does not fit in what
Windows can promise.** Every load pushed the PC past its limit and Windows had
to enlarge the page file on the spot. At the moments of those crashes it was
about 25,900 to 27,700 MB (the limit minus the RAM). Ten minutes after the
last run it was back at 9,740 MB.

Part of the 24,800 MB that was already committed is mine too: Docker Desktop
was not running before this session. I started it for the sandbox.

**Source 2: Windows' event log for the evening.**

| Time | Record |
|---|---|
| 19:48:43 | First crash of the model server (E01). |
| 19:48:43 | Windows: "Your system is low on virtual memory. Windows is increasing the size of your virtual memory paging file. During this process, memory requests for some applications may be denied." |
| 20:10:11 | Second crash (E03). |
| 20:10:12 | Windows: the shadow copy service "could not create a new paged heap. The system may be low on virtual memory." |
| 20:10:12 | Windows: "The shadow copies of volume C: were deleted because the shadow copy storage could not grow in time." |
| 20:16 to 21:04 | 18 more crashes of the model server. |
| about 21:06 | Claude Code ends the benchmark: PC critically low on memory. |

No other program is recorded as crashing that evening.

**What this means, plainly.**

1. **I ran the PC out of virtual memory, repeatedly, and did not see it.** The
   harness watched free RAM and would have stopped at 1,200 MB. Free RAM went
   as low as 2,134 MB (in E03, at 20:10) and never tripped that. The number
   that ran out is one the harness did not look at.
2. **It cost something that cannot be put back.** At 20:10:12 Windows deleted
   the shadow copies of drive C:. Those are what System Restore points and
   "previous versions" of files are stored in. The timing (one second after a
   crash, with a low-virtual-memory message in the same second) points at my
   benchmark. Your files are untouched. Older restore points are gone.
3. **The load crashes are probably the same problem, but that is not proven.**
   The first two crashes coincide to the second with Windows saying memory
   requests may be refused, and a refused request inside the GPU start-up code
   would produce exactly this error. But the ten dumps show about 12,000 MB of
   room at the moment each was written, which is a few seconds after the crash
   and may be after the page file had finished growing. A test that would
   settle it is easy (give Windows a large fixed page file and count crashes
   over 30 loads) but it needs a setting that is yours to change.
4. **This is not special to the harness.** The model needs the same memory
   when it is loaded from Ollama's own window.

**What was changed in the harness** (all with unit tests):

- It reads committed memory as well as RAM, and writes both into every sample.
- It refuses to load the model unless 14,500 MB of RAM and 26,000 MB of
  commit room are free (the measured need plus a 3,000 MB floor, rounded up).
  The same check runs before every benchmark block and before every retry.
- A run is now stopped when free RAM falls under 3,000 MB (it was 1,200).
- The watchdog now starts before the model is loaded, looks four times a
  second while it loads, and can stop a load half-way. One reading under
  3,000 MB of commit room ends the run.
- `python -m paddock doctor` shows both numbers.

**A second thing that eats RAM: the server's prompt cache.** The model server
keeps a cache of earlier conversations in system RAM, separate from the cache
of E03. Its own log says so: `prompt cache is enabled, size limit: 8192 MiB`.
Whenever a request does not continue the previous one, the old state is saved
there. In E03's "changing start" arm that happened on every request, and free
RAM fell from 3,625 MB to 2,134 MB in twelve requests. The harness keeps its
prompt start fixed, so in a real run this cache only grows when old history
is cut (rarely). The log names the switch (`--cache-ram 0`). I did not turn it
off, because I could not run the model to check that the switch arrives and
does what it says. It is the first thing to try once the model may run again:
put `LLAMA_ARG_CACHE_RAM = "0"` under `[model.server_env]` and look for the
line in `server.log`.

*Tried on 2026-12-10* with `configs/no-prompt-cache.toml` (run
`runs/20261210-003018-cache-off`, default settings otherwise). The server's
log says ``prompt cache is disabled - use `--cache-ram N` to enable it``, where
the run before it (`runs/20261210-001417-smoke3`) says `prompt cache is
enabled, size limit: 8192 MiB`. So the switch arrives. The run itself was
clean: 3 turns, the right answer, no alarm. It is not the default yet: one
run shows the switch works, not what it costs when old history is cut.

**The consequence.** On the PC as it is tonight the harness refuses to start:
17,700 MB of room, 26,000 needed. That is the correct behaviour until one of
two things changes, and both are your decision:

- *Give Windows a larger fixed page file* (System, Advanced system settings,
  Performance, Advanced, Virtual memory: untick "Automatically manage", set
  an initial size of about 40,000 MB on C:, restart). It costs 40 GB of disk
  and, as far as I can tell, nothing else: the extra promise should almost
  never be used, because the GPU's share of the commit is only touched if
  Windows has to move the model off the card.
- *Or close programs before a run* until `doctor` passes. About 8,300 MB of
  commit has to go. Docker Desktop must stay, the harness needs it.

---

## E12. What a long conversation costs in RAM (2026-12-10)

Not planned. Found while reading the memory samples of the task evals (E13).
One attempt, `runs/20261210-010657-eval-shipped-find-vuln`, was the longest
run of the night: 27 turns, 714 s. Its free RAM went down to 3,504 MB. The
watchdog ends a run at 3,000. Nothing was run for this section. Every number
is from that run's transcript and its server log.

**What the samples show.**

| Moment | Prompt size | Free RAM |
|---|---|---|
| Turn 1, model just loaded | 1,406 tokens | 8,134 MB |
| Turn 24, just before the harness cut old history | 24,516 tokens | 4,884 MB |
| First sample after the cut | 16,283 tokens | 3,929 MB |
| Lowest sample, two turns later | 18,342 tokens | 3,511 MB (the watchdog's own lowest reading: 3,504) |

Room before Windows' commit limit never went under 30,113 MB in that run.
This is about RAM only.

**Where the RAM went, from the server's log.** Two different things.

1. *Context checkpoints.* The log says `context checkpoints enabled, max =
   32, min spacing = 8192`. While a conversation grows, the server keeps
   snapshots of its state so that it could go back to an earlier point
   without reading everything again. Each one is 71.522 MiB of system RAM
   (the log gives the size with every `created context checkpoint` line),
   and it makes about two per turn until it holds 31. That is 2,217 MiB.
2. *The prompt cache* (the "second thing that eats RAM" of E11). When the
   harness cut the history after turn 24, the next request no longer
   continued the one before it. The server then put the old conversation
   aside: `saving prompt with length 25596, total state size = 761.228 MiB`,
   and after it `cache state: 1 prompts, 2978.423 MiB (limits: 8192.000
   MiB ...)`. The 2,978 is the 761 plus the 31 checkpoints, which go into the
   cache together with the conversation they belong to.

**The arithmetic, and where it stops.** From turn 1 to turn 24 free RAM fell
by 3,250 MB. The checkpoints account for 2,217 MiB of that. I did not measure
where the other 1,000 MB went (the sandbox's virtual machine grows too while
commands run in it). At the cut it fell by another 955 MB at once, which
fits the 761 MiB copy that was saved.

**What follows. The first point is a prediction, not something seen.**

- After the cut the server starts a new set of checkpoints for the new
  conversation (the log shows it going back to its first one and erasing
  the rest), while the old set stays in the cache. A new set costs about two
  checkpoints a turn, 143 MiB, up to 2,289 MiB. This run ended three turns
  after its cut, 511 MB above the watchdog's limit. That is three or four
  more turns. So on this PC one cut of the history is survivable, and a run
  that goes on long after it, or has a second cut, probably is not.
- The cache cannot pay for itself in this harness. It helps when a later
  request returns to an **old** conversation. The harness never does: the
  history grows, or it is cut, and what was cut is not sent again.
- The server logs of all 30 runs up to the end of the evals hold one such
  save, this one. Only this run reached a cut.

**What was changed.** Chat mode turns the prompt cache off for its own
server (`LLAMA_ARG_CACHE_RAM=0`, the switch tried in E11). In a chat every
`/clear` and every cut of the history is exactly this case, and a session
lasts hours. `run` is unchanged: `configs/no-prompt-cache.toml` holds the
switch, and making it the default for runs is one line. I did not do that
on my own because the task evals of E13 ran with the cache on.

**Seen in a real chat afterwards** (`runs/20261210-020603-chat-e2e`, E14):
the server's log says `prompt cache is disabled`, and it holds no `saving
prompt` line. Free RAM was 6,794 MB just before `/clear` and 7,541 MB after
the first answer of the new conversation. With the cache on, a `/clear` is
where the 761 MiB copy would have been made. That session had six messages
and no cut of the history, so it says nothing about the checkpoints.

**Not tried.** The number of checkpoints has a switch of its own in this
build (`LLAMA_ARG_CTX_CHECKPOINTS`; the name is in the server's files, I did
not run it). 32 of them cost up to 2,289 MiB per conversation. What they buy
for this model I have not measured, so they stay as they are.

---

## E13. Do the fast settings cost the model anything on real tasks? (2026-12-10)

**Question.** Draft depth 2 and batch 1,024 make the model write and read
faster (E09). Draft depth also changes what it writes (E02b, E02c). Does it
still solve the tasks?

**The rule, written down before the run** (E02b, and the settings table as
it stood on 2026-12-09): a setting that changes the output becomes the
default only if the model solves as many tasks with it as without, and no
attempt is left unscored.

**Method.** Four tasks in `evals/tasks/`: answer a question about a log file
(data-question), find two planted security holes (find-vuln), fix a bug so
that the tests pass (fix-bug), write code to a specification
(implement-spec). Each is judged by a check that does not ask the model, and
the checks were proven beforehand (`eval --validate`, 13 of 13, and again
after the evals with the same outcome). Three
attempts per task per setting, so 12 attempts each. Every attempt gets a
fresh model server and a fresh sandbox, and at most 40 turns and 900 s.
`configs/eval-shipped.toml` (draft 4, batch 512) ran first, then
`configs/eval-tuned.toml` (draft 2, batch 1,024), on the same code, one
after the other from one detached launcher. The PC was not idle: I edited
files and ran the unit tests meanwhile, which uses the CPU. That can move
the speeds below by a few percent. It cannot move a task from failed to
solved.

**Results** (`evals/results/20261210-005514-shipped.json`,
`evals/results/20261210-013059-tuned.json`).

| Task | Shipped: solved | Turns | Writing speed | Fast: solved | Turns | Writing speed |
|---|---|---|---|---|---|---|
| data-question | 3 of 3 | 5, 4, 5 | 35.3 tok/s | 3 of 3 | 6, 8, 6 | 43.7 tok/s |
| find-vuln | 3 of 3 | 8, 27, 14 | 32.8 | 3 of 3 | 10, 7, 8 | 42.3 |
| fix-bug | 3 of 3 | 6, 5, 5 | 36.2 | 3 of 3 | 7, 6, 6 | 47.5 |
| implement-spec | 3 of 3 | 20, 11, 6 | 36.9 | 3 of 3 | 8, 6, 8 | 47.1 |
| All | **12 of 12** | | 34.1 overall | **12 of 12** | | 43.9 overall |

Writing speed is the median of the three attempts. "Overall" is all tokens
written divided by all time spent writing: 29% faster with the fast
settings. No attempt was left unscored in either run, and none had a
clean-up problem.

**What this shows, and what it cannot.**

- By the rule, the fast settings pass.
- Both settings solved everything. A test that both pass at 100% cannot
  show a small loss, only that there is no large one on these four kinds of
  task. Three attempts per task is also few.
- The turn counts say nothing about which setting is "better". With the
  same setting, find-vuln took 8, 27 and 14 turns. That spread is larger
  than any difference between the two columns.
- The total time (1,813 s shipped, 953 s fast) is not a fair comparison
  either: one shipped attempt alone took 714 s (the 27-turn one, E12).

**Decision.** Draft depth 2 and batch 1,024 are the harness's defaults from
now on (`paddock/config.py`). `configs/shipped.toml` goes back to 4 and 512.

**The campaign that stopped itself.** The first try of the shipped run, at
00:44, solved two attempts and then ended with `only 13563 MB of RAM is
free; loading the model needs 14500`. That was my campaign code, not the
PC. The memory check of attempt 3 ran right after attempt 2's model server
was stopped, before Windows had taken its 10 GB of RAM back. A few seconds
later 19,275 MB were free (read by hand at the time; that reading is in no
file). A campaign ends at the first refusal of
this kind on purpose (the next attempt would meet the same PC), so it
stopped. The fix: between two attempts the campaign now waits up to 60 s
for the memory to come back before it lets the next attempt check (with a
test). A second try at 00:54 was started in a way that tied it to my own
session, so I stopped it with the STOP file while it loaded the model for
its first attempt (0 of 0 scored), and started the third try detached at
00:55. That third try is the one in the table. The two attempts of the
first try (both solved) are not among the 12.

**The PC during all of it.** The night's 30 run folders up to the end of
the evals each started a model server. No load crashed: 0 `CUDA error`
lines in the 30 server logs. One of the 30 is the hard-kill test (E10),
which is killed on purpose and writes no summary. In the other 29: GPU
memory back at its starting level after every one, no clean-up problem,
and no watchdog alarm except the STOP file I created myself. Lowest free
RAM 3,504 MB (E12). Lowest room before Windows' commit limit 30,113 MB.

---

## E14. What Ctrl+C does to the GPU lock (2026-12-10)

**Question.** The GPU lock is a small WSL process that holds
`/tmp/gpu.lock` for as long as the harness uses the GPU. The first reviewer
of chat mode suspected that Ctrl+C kills it: in a Windows console, Ctrl+C
is delivered to every program attached to the console, and that process is
one of them. If so, the lock is free for the other agent while the model is
still on the GPU. That is the one order of events the lock exists to
prevent.

**Guess before the run.** That the reviewer is right. I did not know
whether one flag at the start of the helper would be enough, or which.

**Where the scripts are.** `bench/realconsole/` (its README says how each
is started). What they wrote that night is kept in
`bench/results/realconsole-20261210/`.

**Method.** No model, no GPU. A probe takes a lock on a test file
(`/tmp/paddock-ctrlc-probe.lock`) through the harness's own lock code, on a
console that nobody can see, sends that console a real Ctrl+C
(`GenerateConsoleCtrlEvent`), waits 3 s and asks two things: does the
harness still think it holds the lock, and can a second process take it.
Five arms: the helper started as it was, started in a new process group,
started without a console window, started with both, and as it was once
more at the end.

**Result 1: as it was, the lock is lost.**

| How the helper is started | Harness still holds it | Free for another process |
|---|---|---|
| As it was (first run) | no | **yes** |
| New process group | yes | no |
| No console window | yes | no |
| Both | yes | no |
| As it was (again, last) | no | **yes** |

Either flag alone is enough. The harness now uses both for the lock helper
(`OWN_CONSOLE` in `winjob.py`), and the new process group for the `docker`
commands and for `nvidia-smi` (`NO_CTRL_C`). The model server is started as
before and still gets the Ctrl+C: it leaves the GPU at once, which is what
the tear-down would make it do anyway.

**Result 2: with the change in the harness's own code.** The probe again,
this time with no flags of its own, plus two more arms.

| Arm | What was seen |
|---|---|
| Ctrl+C | the harness still holds the lock, not free for others; `release()` then frees it in 0.02 s |
| Ctrl+Break | the same; `release()` in 0.00 s |
| The harness is killed outright (no clean-up code runs) | the lock is free 0.1 s after the kill, and no helper process is left inside WSL |

The third arm matters as much as the first two. A helper that Ctrl+C
cannot reach must still die with the harness, or a crashed harness would
hold the lock for ever. It does, because Windows ends it together with the
harness (the job object of E10b).

**Result 3: a real chat, Ctrl+C in the middle of an answer**
(`runs/20261210-020953-chat-ctrlc`). The model was loaded and writing.

| Moment | GPU memory in use | Lock free for another process |
|---|---|---|
| Just before Ctrl+C | 11,357 MiB | no |
| First reading after it (logged 0.4 s later) | 858 MiB | no |
| Second reading (logged 0.8 s later) | 858 MiB | yes |

(The times are from the log's time column. The driver's own labels, "+0.0s"
and "+0.6s", count from its first reading.) "Empty" here means back at the
level from before the model was loaded, which was 855 MiB: other programs
use that much. The lock was given back after the GPU was empty, not before. The screen
showed "Ctrl+C: stopping. The changes are saved and everything is cleaned
up first" at once, the session ended with exit code 0 and
`aborted: Ctrl+C`, with no clean-up problem, no sandbox left and the lock
free.

**The whole session before it** (`runs/20261210-020603-chat-e2e`, typed by
a driver program into a console nobody could see, the model for real):

| Step | What was seen |
|---|---|
| Start to first prompt, model load included | 26 s |
| Two messages, one of them pasted with line breaks | answered, 3 turns each |
| Model loaded | GPU 11,359 MiB, free RAM 7,349 MB, lock not free for others |
| 30 s without a key (`--idle-minutes 0.5`) | model unloaded; GPU 855 MiB; lock **free** for others |
| Next message | lock taken again, model loaded again (17 s by the server's log), then answered in 8 s; GPU 11,375 MiB, lock not free |
| Esc while the model wrote | prompt back in 0.3 s; the next message was answered |
| `/diff`, `/clear`, a message in the new conversation, `/exit` | all as expected; exit code 0, `chat_ended`, no clean-up problem, GPU back at 855 MiB |

**Result 4: a second Ctrl+C during the clean-up**
(`bench/realconsole/ctrlc/probe.py`). After review H the tear-down was
changed once more: a Ctrl+C that arrives while it runs is noted, not
delivered. This probe is the check of that on a real console. The console,
the two Ctrl+C events and the harness's whole `run_task` are real. The
lock, the model server, the model and the box are the stand-ins of the unit
tests, and "save the changes" is made to take three seconds so that the
second Ctrl+C lands inside it. No model is loaded.

| Check | Seen |
|---|---|
| First Ctrl+C, during the work | answered at once: "Ctrl+C: stopping. The changes are saved ..." |
| Second Ctrl+C, 0.7 s into "save changes" | the step finished; then "Ctrl+C seen. The clean-up goes on; it is not stuck." |
| The rest of the tear-down | every step ran, the lock was released last, no clean-up problem |
| Afterwards | exit code 0, no traceback, Ctrl+C works as before |

The lock probe of Result 2 was run again after the same change, with the
same outcome.

**What this does not show.**

- Each arm ran once (the "as it was" arm twice, the final lock probe three
  times). The result is not a matter of timing, so I did not repeat it.
- The real session of Result 3 ran on the code as it was BEFORE the change
  of Result 4. With the real model, the newer code has only Result 4 and
  the unit tests behind it.
- Closing the console window was not tried. Windows then ends every
  program of the console within seconds, the harness included, and nothing
  is saved. That was so before and is so now.
- With `own_server = false` the model lives in your own Ollama, which is
  not attached to the console and is not touched by Ctrl+C.

---

## Where the settings ended up

| Setting | As shipped | Fastest measured | In the harness now | Why |
|---|---|---|---|---|
| Prompt layout | | fixed start, history only grows | built in, tested | E03: 0.6 s against 6.1 s of waiting by turn 6 |
| Context window | | 8,192 | 32,768 | E04: a capability setting; 32,768 costs 10% |
| Draft depth | 4 | 2 (+36%) | **2** since 2026-12-10 (4 in `configs/shipped.toml`) | E02, E09a. Changes what is written (E02b, E02c). The task evals that had to clear it: 12 of 12 with it, 12 of 12 without (E13) |
| Batch size | 512 | 2,048 reads +87% | **1,024** since 2026-12-10 (512 in `configs/shipped.toml`) | E07, E09b. 1,024 gets +40% reading for about 300 MB of RAM; 2,048 costs about 900 MB, and memory is what this PC is short of. Cleared together with draft depth (E13): the evals ran the two as one setting, never batch 1,024 alone |
| CPU threads | 12 | no difference | 12 | E01 |
| GPU memory kept free | 1,024 MiB | 256 MiB (+5%) | 1,024 MiB | E05: at 256 the GPU memory meter breaks |
| Cache precision | 16-bit | 4-bit (+11%) | 16-bit | E06: lossy, and nothing here can prove it harmless |
| Memory mapping | off | no difference | off | E08: on leaves 6,100 MB less free RAM |
| Server's prompt cache | on, up to 8,192 MiB of RAM | | **off in `chat`** (with the harness's own server, the default), on in `run` (off with `configs/no-prompt-cache.toml`) | E11, E12: every cut of the history puts about 3 GB of RAM there, and the harness never goes back to what it cut |
| Context checkpoints | 32 | | 32 (not touched) | E12: up to 2,289 MiB of RAM per conversation. There is a switch; what the checkpoints buy was not measured |

The rule from E02b stands: a setting that changes the model's output is only
made the default after the model solves as many tasks with it as without. On
2026-12-10 that check was run for the two fast settings and they passed
(E13), so they are the default now. The prompt cache and the checkpoints do
not change what the model writes. They are a question of RAM.

## Not run (and the exact command for each)

On 2026-12-09 this was a list of five things that needed the model, when
all model runs had stopped with E11. All five were run on 2026-12-10, after
the page file was enlarged:

| What | Where the result is |
|---|---|
| Task evals, shipped and fast settings | E13 |
| E09b, the missing half | E09b, "Run in full on 2026-12-10" |
| E02c controls | E02c, "The controls" |
| E10 hard kill | E10 |
| The prompt cache switch | E11, "Tried on 2026-12-10", and E12 |

What is still not run:

| What | Command | What it would settle |
|---|---|---|
| A long run with the prompt cache off | `python -m paddock --config configs/no-prompt-cache.toml run ...` on a task long enough to cut its history twice | Whether `run` should have the cache off by default, as `chat` has (E12) |
| Fewer context checkpoints | `LLAMA_ARG_CTX_CHECKPOINTS = "4"` under `[model.server_env]` | Whether 2 GB of RAM per conversation can be had back, and what it costs after a cut of the history (E12) |
| Harder eval tasks | new folders under `evals/tasks/` | Whether the fast settings lose anything where the model does not already solve everything (E13) |
| A hard kill of a chat session | `python bench/hardkill.py` does it for `run` | That chat leaves as little behind as a run does (same code, not shown separately) |

The eval tasks themselves are checked (`python -m paddock eval --validate`, no
model needed): each check fails on the unsolved task and passes on a reference
answer, 13 of 13.

About E10, as it stood on 2026-12-09, before the full test was run (E10
below has the full test):

- *The model, its server and the lock, by accident.* When Claude Code ended
  the benchmark it killed the process with no warning, in the middle of a
  model load. Afterwards nothing was left: no server on port 11435, GPU memory
  back at 884 MiB, no process of mine alive, GPU lock free. One observation,
  of the benchmark path.
- *The sandbox container, on purpose (E10b below).*

---

## E10. What is left when the harness is killed in the middle of a run? (2026-12-10)

**Question.** A run holds four things: the sandbox container, the private
model server, the model's GPU memory and the GPU lock. If the harness process
is ended from outside, none of its clean-up code runs. Do the four go away
anyway?

**Guess.** None was written down before this run. The nearest thing is E10b
below (the container alone, gone after 0.6 s) and the accident described
under "Not run" above.

**Method.** `python bench/hardkill.py` started a real run at the default
settings (32,768 context) with a long writing task, waited until the loop was
running and 10 seconds more, ended the harness with TerminateProcess, and
watched the four things for up to 90 seconds.

**Result** (`bench/results/e10-hardkill-20261210-003243.json`):

| What the run was holding | While running | After the kill |
|---|---|---|
| Sandbox container | there | gone in the look that began 0.9 s after the kill |
| Private model server (port 11435) | answering | gone in the same look |
| Model's GPU memory | 11,336 MiB in use | back to 862 MiB (862 before the run) in the first look |
| GPU lock | held | free in the first look |
| Your own Ollama | not looked at during the run (no model loaded before it) | no model loaded |

**How exact the times are.** Not very. The script stamped every look of a
pass with the time the pass began, and one pass takes up to about a second
(it asks Docker, the port, `nvidia-smi` and WSL in turn). So "0.0 s" in the
raw data means "in the first pass" and "0.9 s" means "in the second". What
the run does show is that all four were gone within about two seconds. The
script now takes the time after each look; it was not run again.

**What it means.** A killed harness leaves nothing behind on this path. One
trial: it shows the mechanism works, not how often.

---

## E10b. Does the box go away when the harness is killed? (2026-12-09)

This one needs no model, so it could be run.

**Question.** The harness removes its container in a `finally:` block, which
does not run when the process is killed from outside. A small helper process
(the "reaper") is supposed to remove it then. Does it?

**Guess.** Yes when only the harness is killed. No when the harness is killed
together with all its child processes, because the reaper is one of them.

**Method.** `python bench/hardkill.py --box-only` starts a process that starts
a box exactly as a run does, kills that process, and watches Docker's
container list. Twice: once with a plain kill, once with a kill of the whole
process tree.

**Result** (`bench/results/e10b-hardkill-box-20261209-214943.json`):

| Kill | Container |
|---|---|
| The owner only | gone after 0.6 s |
| The owner and all its child processes | still there after 20 s (then removed by the script) |

**What it means.** Both guesses held. The second row is not a failure of the
test, it is the limit of the design, and it is why there are two more lines of
defence behind the reaper: the box's main process is a `sleep` that ends by
itself, and the next run removes leftover boxes once it holds the GPU lock.
One trial each: this shows the mechanism works, not how often.

---

## Checked by other models

The rule for this project is that the model that wrote something does not
get to be the one that says it is right. The reviews below were done by
other models, each given the work and not my conclusions. Their reports are
in `docs/reviews/`.

| Review | By | What it did | What it found |
|---|---|---|---|
| A, the code | Claude Sonnet | read the code for ways to break it | 1 critical (saving the changes could exhaust host memory), 3 high, about 40 smaller; all four fixed |
| B, this notebook | Claude Haiku | recomputed about 190 numbers from the raw files, the crash dumps and the Windows event log | about 175 matched; 13 did not |
| C, the documents and the fixes | Claude Sonnet | checked every statement about the code against the code, and reviewed the code written after review A | 12 false statements; 11 new bugs (1 high) |
| D, the fixes after C | Claude Sonnet | checked each of C's findings against the changed code, broke the code twelve ways to see whether a test notices, read the two scripts that cannot be run | all 11 bugs fixed; 13 new findings (2 medium) |
| E, chat mode | Claude Sonnet | read the new code, ran three experiments of its own and nine mutations | 0 critical, 0 high, 7 medium, 13 low |
| F, the numbers of 2026-12-10 before the evals | Claude Haiku | recomputed E02c, E09b, E10 and E11's new numbers from the raw files | about 69 matched; 1 did not (a prompt size, off by 2 tokens); 3 wording notes |
| G, the fixes after E | Claude Sonnet | checked each of E's findings, ran 4,000 random histories through the new cutting rule, six whole-session scenarios and twenty mutations | of E's 20: 12 fixed, 6 partly, 2 not; 15 new findings (4 medium, 11 low) |
| H, the fixes after G | Claude Sonnet | checked each of G's findings, ran 57 mutations of the new code, 4,000 random histories and its own whole-session probes | of G's 15: 12 fixed, 2 partly, 1 written down; 10 new findings (1 medium, 9 low) |
| I, the numbers of E12 to E14 | Claude Haiku | recomputed every number of E13 and E14 and the new parts of E12 and "Load crashes" | 0 mismatches; 4 wording notes, all taken; 2 numbers that are in no file |

What review B changed in this notebook: the method section claimed every arm
writes the same words (false for five experiments, and it weakens every speed
comparison made with drafting on); E03 was described as having twice the data
it has; a paragraph in E06 said batch size and memory margin do not change the
arithmetic (they do, in the last digits); my explanation of the broken GPU
meter in E05 did not fit the numbers; and seven rounding slips. All are
corrected above, in place.

What review C changed in the code: the probe script `bench/neartie.py` loaded
the model with no watchdog and retried a crashed load without checking memory
(the exact pattern of E11; it had not been run in that form); the hard-kill
script could not have worked (it waited for a line that stays in a buffer);
the watchdog stopped watching after its first alarm; a slow GPU reading could
blind the memory check for up to ten seconds; a benchmark stopped between two
blocks reported success; eval attempts that failed because of the PC were
scored against the model. All fixed and covered by tests
(`tests/test_review_c.py`), and the sandbox attack suite was run again
afterwards (33 of 33).

What review D changed: the time limit on copying the workspace out of the box
only looked at the clock between two reads, so a box that goes silent could
hold the harness (and the GPU lock) for ever, and a copy that was cut was
deleted together with the whole change report; after an alarm during a model
load the harness asked the server to unload before ending it, which can wait a
minute; a benchmark in which every block fails reported success. Fixed, with
tests. Each round found fewer and smaller things (1 critical, then 1 high,
then 2 medium), which is the direction it should go, but it did not reach
zero. The fixes made after review D were not reviewed again as such. The
files they are in were read again by reviews E and G, for chat mode.

What review E changed (chat mode, first version): an idle session gave the
memory back but kept the GPU lock, while the screen said the GPU was free;
the rule that cuts old history, made for one task, kept a chat's first
request for ever and left answers without their question; loading the model
again after an idle unload checked less than a start does; a pipe that
stays open and silent hid a watchdog alarm; "backslash, Enter" removed
characters from pasted shell lines; a session that outlived its box lost
the whole workspace without a word; and the suspicion about Ctrl+C that E14
then showed to be true.

What review G changed: two messages of just under half the window, one
after the other, wedged the conversation until `/clear`; with
`own_server = false` a model that your own Ollama had dropped was loaded
again with no memory check; a second Ctrl+C during the tear-down killed
the step that saves the changes; and this notebook said the prompt cache
was off in a chat before the code did it. Fixed, with tests
(`tests/test_review_g.py`).

What review H changed: a model name without a tag (`qwen3`, which Ollama
lists as `qwen3:latest`) made the new question "is the model still
there?" answer no for ever, so every chat message was refused (the one
medium finding; the model used here has a tag, so it did not show); a
second Ctrl+C that arrived while the first was being answered came out as
a traceback; the screen promised "a minute" for a clean-up whose time
limits add up to ten; Ctrl+C while the model was still loading counted as
a session that ended well; a wait for the GPU lock with no time limit could
not be ended by Ctrl+C. Fixed, with tests (`tests/test_review_h.py`), and
each fix was broken again in a copy to see that its test fails (14 of 14).
Written down and not changed: `/exit now` goes to the model (the screen
now says so), and what the keyboard reader does when the console cannot
say what a key was (`DESIGN.md`, 7.10).

Review H found no order of events in which the model is on the GPU while
the lock is free. The rounds for chat mode went 7 medium, then 4, then 1.
**The fixes made after review H have been checked by tests, by the probes
of E14 and by no other model.**
