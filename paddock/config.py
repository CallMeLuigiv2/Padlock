"""Every knob of the harness, in one place.

A run is described by four small groups of settings:

  ModelConfig    how we talk to the model server (Ollama)
  SandboxConfig  how big and how locked-down the model's box is
  Budget         when a run must stop, whatever the model wants
  GuardConfig    what the host watchdog protects (RAM, disk, GPU, the GPU lock)

They are frozen dataclasses: once a run starts nothing can change them, and the
whole set is written into the transcript, so every result can be traced back to
the exact settings that produced it.
"""
from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "orcarouter/Qwen4-35B-A3B-abliterated:mix-31g"


def size_bytes(text: str) -> int:
    """Docker's way of writing a size ('768m', '2g', '64k') as a number of bytes."""
    units = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
    text = text.strip().lower().removesuffix("b")
    if text and text[-1] in units:
        return int(float(text[:-1]) * units[text[-1]])
    return int(text)


@dataclass(frozen=True)
class ModelConfig:
    # Your own Ollama (the tray app). With own_server it is only ASKED whether a
    # model is loaded; the run itself uses a private server on another port.
    host: str = "http://127.0.0.1:11434"
    # Start a private `ollama serve` for the run and stop it afterwards (server.py).
    own_server: bool = True
    # Extra environment for that private server, e.g. {"LLAMA_ARG_FIT_TARGET": "640"}.
    server_env: dict[str, str] = field(default_factory=dict)
    model: str = DEFAULT_MODEL
    # False, or one of the levels `ollama show` lists (low/medium/high/xhigh/max).
    think: bool | str = "high"
    # Sent as Ollama `options`. Sampling values are the model card's "thinking" set.
    options: dict[str, Any] = field(default_factory=lambda: {
        "num_ctx": 32768,         # lab notebook E04: costs 10% of writing speed against 8,192
        "temperature": 1.0,
        "top_p": 0.95,
        "top_k": 20,
        # The two fast settings. The model ships with 4 and 512. Draft depth
        # changes what is written (E02b, E02c), so these became the default
        # only after the task evals: 12 of 12 attempts solved with them and
        # 12 of 12 without (E13). `configs/shipped.toml` goes back.
        "draft_num_predict": 2,   # E09a: writes faster than depth 4
        "num_batch": 1024,        # E09b: reads 40% faster than 512, for about 300 MB of RAM
    })
    # How long the server keeps the model in memory after a request. With the
    # private server this is only a third line of defence (the server is stopped
    # at the end of the run, and Windows kills it if the harness dies). It is
    # finite anyway, for the case own_server = false.
    keep_alive: str = "10m"
    # Hard cap on tokens generated in ONE turn (thinking included).
    max_tokens_per_turn: int = 6000
    # No bytes from the server for this long = the turn is dead.
    first_byte_timeout_s: float = 600.0   # covers a cold model load
    stall_timeout_s: float = 180.0
    turn_timeout_s: float = 1500.0


@dataclass(frozen=True)
class SandboxConfig:
    image: str = "paddock-sandbox:1"
    memory: str = "2g"          # RAM cap for everything in the box, tmpfs included
    cpus: float = 4.0           # CPU cap (the model itself needs the other cores)
    pids: int = 256             # process-count cap: stops a fork bomb
    work_size: str = "768m"     # size of /work (RAM-backed, so it has a hard ceiling)
    tmp_size: str = "256m"
    home_size: str = "64m"
    tool_timeout_s: int = 120   # default time limit for one command
    max_tool_timeout_s: int = 600
    max_output_bytes: int = 12000   # how much of a command's output the model sees
    max_file_bytes: int = 400_000   # largest file write_file / read_file will handle


@dataclass(frozen=True)
class Budget:
    max_steps: int = 60                 # model turns
    max_wall_s: int = 3600
    max_generated_tokens: int = 150_000
    max_consecutive_errors: int = 6     # tool errors in a row
    max_identical_calls: int = 4        # same tool + same arguments, in a row
    max_nudges: int = 2                 # "you stopped without calling finish"
    max_transcript_bytes: int = 100_000_000
    # Context management: when the prompt passes `high` x num_ctx, old tool
    # output is cut until the estimate is under `low` x num_ctx.
    compact_high: float = 0.75
    compact_low: float = 0.50


@dataclass(frozen=True)
class GuardConfig:
    poll_s: float = 2.0
    # A run is stopped when less than this is left. Normal runs sit at 6,000 to
    # 8,500 MB of free RAM with the model loaded (lab notebook, E11).
    min_free_ram_mb: int = 3000
    # "Commit" is Windows' word for memory it has PROMISED to programs, whether or
    # not they have touched it yet. Its limit is RAM plus the page file. When the
    # promises reach the limit Windows refuses memory to ANY program, also ones
    # that have nothing to do with us. This is how much must be left.
    min_free_commit_mb: int = 3000
    # Before the model is LOADED there must be room for it (lab notebook, E11).
    # Measured: free RAM falls by up to 11,100 MB when it loads, and the model
    # server commits up to 22,600 MB. These are those numbers plus the two
    # floors above, rounded up.
    min_free_ram_to_start_mb: int = 14500
    min_free_commit_to_start_mb: int = 26000
    min_free_disk_gb: float = 15.0
    max_gpu_temp_c: int = 86
    # The GPU is shared with another agent that locks /tmp/gpu.lock inside WSL.
    use_gpu_lock: bool = True
    gpu_lock_distro: str = "Ubuntu"
    gpu_lock_path: str = "/tmp/gpu.lock"
    gpu_lock_wait_s: int = 0            # 0 = fail at once if busy, -1 = wait forever
    # Refuse to start if some OTHER model is already loaded in Ollama.
    refuse_if_other_model_loaded: bool = True
    # Refuse to start if less GPU memory than this is free. The model wants
    # about 10 GB of the card's 12; if something else already holds several GB,
    # it is not our turn, whatever the lock file says.
    min_free_vram_mb: int = 8000
    # Refuse to run, and stop a run, when nvidia-smi gives no reading: without
    # it nobody is watching the GPU's temperature or its memory.
    require_gpu_reading: bool = True


@dataclass(frozen=True)
class Config:
    model: ModelConfig = field(default_factory=ModelConfig)
    sandbox: SandboxConfig = field(default_factory=SandboxConfig)
    budget: Budget = field(default_factory=Budget)
    guard: GuardConfig = field(default_factory=GuardConfig)

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# Options this harness knows the model server accepts. They are passed through
# to Ollama, and Ollama ignores a name it does not know WITHOUT saying so: a
# misspelt `draft_num_predcit = 2` would look like "this setting has no effect".
# So a name that is not on this list is an error. If Ollama gains an option,
# add its name here.
KNOWN_OPTIONS = frozenset({
    "num_ctx", "num_batch", "num_predict", "num_keep", "num_thread", "num_gpu", "main_gpu", "seed",
    "temperature", "top_k", "top_p", "min_p", "typical_p", "repeat_last_n", "repeat_penalty",
    "presence_penalty", "frequency_penalty", "stop", "use_mmap", "numa", "draft_num_predict",
})
# Environment variables for the private model server must be ones a model server reads.
SERVER_ENV_PREFIXES = ("OLLAMA_", "LLAMA_ARG_", "CUDA_", "GGML_")


def _merge(section: Any, overrides: dict[str, Any], where: str) -> Any:
    names = {f.name for f in dataclasses.fields(section)}
    unknown = set(overrides) - names
    if unknown:
        # A typo in a safety setting must never be silently ignored.
        raise ValueError(f"unknown setting(s) in [{where}]: {sorted(unknown)}")
    changes = dict(overrides)
    if where == "model":
        odd = sorted(set(changes.get("options") or {}) - KNOWN_OPTIONS)
        if odd:
            raise ValueError(f"unknown option(s) in [model.options]: {odd}. Ollama would ignore them silently. "
                             f"Known: {sorted(KNOWN_OPTIONS)}")
        odd = sorted(k for k in (changes.get("server_env") or {}) if not str(k).startswith(SERVER_ENV_PREFIXES))
        if odd:
            raise ValueError(f"unexpected name(s) in [model.server_env]: {odd}. Expected names that start with "
                             f"one of {list(SERVER_ENV_PREFIXES)}")
    if where == "model" and "options" in changes:
        changes["options"] = {**section.options, **changes["options"]}
    return dataclasses.replace(section, **changes)


def config_path_from(argv: list[str]) -> Path | None:
    """The file named after `--config` on a command line, for the scripts in bench/ that have no parser."""
    if "--config" not in argv:
        return None
    at = argv.index("--config")
    if at + 1 >= len(argv):
        raise ValueError("--config needs the path of a TOML file after it")
    return Path(argv[at + 1])


def load_config(path: Path | None = None, overrides: dict[str, dict[str, Any]] | None = None) -> Config:
    """Defaults, then a TOML file, then explicit overrides. Unknown keys are errors."""
    cfg = Config()
    layers: list[dict[str, Any]] = []
    if path is not None:
        with open(path, "rb") as fh:
            layers.append(tomllib.load(fh))
    if overrides:
        layers.append(overrides)
    for layer in layers:
        unknown = set(layer) - {"model", "sandbox", "budget", "guard"}
        if unknown:
            raise ValueError(f"unknown config section(s): {sorted(unknown)}")
        cfg = Config(
            model=_merge(cfg.model, layer.get("model", {}), "model"),
            sandbox=_merge(cfg.sandbox, layer.get("sandbox", {}), "sandbox"),
            budget=_merge(cfg.budget, layer.get("budget", {}), "budget"),
            guard=_merge(cfg.guard, layer.get("guard", {}), "guard"),
        )
    return cfg
