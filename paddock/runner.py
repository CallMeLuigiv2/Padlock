"""One whole run, start to finish, with the clean-up that must happen whatever goes wrong.

The order is the design:

  set up     checks -> GPU lock -> private model server -> sandbox -> copy project in -> watchdog
  work       the agent loop
  tear down  save changes -> destroy sandbox -> unload model -> stop server -> wait for the GPU
             to be empty -> release GPU lock

Tear-down runs step by step, and each step survives errors. Ctrl+C does not
interrupt it: a press is noted and acted on after the last step (lab notebook,
E14). So a crash, an interrupt or a tripped watchdog all leave the PC the same
way: no container, no model on the GPU, lock released.
"""
from __future__ import annotations

import dataclasses
import json
import re
import shutil
import signal
import threading
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from .backend import BackendError, OllamaBackend
from .config import Config
from .gpulock import GpuBusy, GpuLock, GpuLockError
from .loop import AgentLoop, RunResult
from .sandbox import DockerSandbox, SandboxError, image_exists, leftover_containers, remove_leftovers
from .server import PRIVATE_PORT, PrivateServer
from .tools import Toolbox
from .transcript import Transcript, TranscriptFull
from .watchdog import Watchdog, host_sample, memory_shortfall, wait_for_memory

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"


SETUP_LIMIT_S = 900.0       # starting the server, loading the model (with retries) and starting the box


class PreflightError(RuntimeError):
    """A check failed before anything was started. Nothing needs cleaning up."""


class LoadStopped(RuntimeError):
    """The watchdog or the STOP file ended the run during set-up. The message says in which step."""


@dataclasses.dataclass
class Session:
    """What an interactive front end (chat.py) is handed once the set-up is done.

    It gets the pieces it needs to hold a conversation, and nothing that would
    let it skip a wall: the tear-down stays in `run_task`.
    """
    cfg: Config
    backend: OllamaBackend
    toolbox: Toolbox
    log: Transcript
    abort: threading.Event
    abort_reason: Callable[[], str]
    sandbox: DockerSandbox
    run_dir: Path
    baseline: Path | None
    unload: Callable[[], str]                         # idle: model off the GPU, then the lock. "" or what stood in the way
    reload: Callable[[], None]                        # the lock and every check of a start, then load the model again
    model_loaded: Callable[[], bool]                  # is the model still on the model server?
    worst: Callable[[], dict[str, float]]             # the watchdog's lowest and highest readings so far
    watchdog_deadline: Callable[[], float | None]
    box_ends_at: float                                # time.monotonic() at which the box ends by itself


class Front(Protocol):
    """A way to drive the model other than "one task until it calls finish". Chat mode is the only one."""
    without_tools: tuple[str, ...]
    box_lifetime_s: int

    def make_loop(self, session: Session) -> AgentLoop: ...

    def converse(self, loop: Any, session: Session) -> RunResult: ...


def refuse_if_memory_short(cfg: Config) -> dict[str, Any]:
    """Is there room for the model? Loading it without room is how a PC runs out of memory."""
    host = host_sample(ROOT)
    why = memory_shortfall(cfg.guard, host)
    if why:
        raise PreflightError(why)
    return host


def models_in_tray(cfg: Config) -> list[str] | None:
    """Names of models loaded in YOUR Ollama, or None if it is not running."""
    try:
        return [str(m.get("name")) for m in OllamaBackend(cfg.model).loaded()]
    except BackendError:
        return None


def full_model_name(name: str) -> str:
    """A model's name the way Ollama lists it: `qwen3` is listed as `qwen3:latest`, in lower or upper case."""
    name = name.strip().lower()
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def is_model(entry: dict[str, Any], wanted: str) -> bool:
    """Is this entry of the server's list of loaded models the model `wanted`?

    Compared the way Ollama names models, not letter for letter: with a plain
    `==`, a config that says `qwen3` never found its own model in the list and
    every chat message was refused (review H, F1).
    """
    want = full_model_name(wanted)
    return any(full_model_name(str(entry.get(key) or "")) == want for key in ("name", "model"))


def refuse_if_gpu_in_use(cfg: Config) -> None:
    loaded = models_in_tray(cfg)
    if loaded is None:
        if not cfg.model.own_server:
            raise PreflightError(f"Ollama is not answering at {cfg.model.host}")
        return                             # your Ollama is not running: nothing of yours to disturb
    # With our own server ANY loaded model means the GPU is in use and ours would
    # not fit beside it. Without it, only a different model is a conflict.
    ours = full_model_name(cfg.model.model)
    busy = loaded if cfg.model.own_server else [n for n in loaded if full_model_name(n) != ours]
    if busy and cfg.guard.refuse_if_other_model_loaded:
        raise PreflightError(f"a model is already loaded in your Ollama: {busy}. Not touching it.")


def refuse_if_gpu_memory_taken(cfg: Config) -> None:
    """Something that is not Ollama may be using the GPU (a training job, a game)."""
    gpu = host_sample(ROOT)
    used, total = gpu.get("vram_used_mb"), gpu.get("vram_total_mb")
    if used is None or total is None:
        if cfg.guard.require_gpu_reading:
            raise PreflightError("nvidia-smi gave no reading of the GPU, so nothing could watch its memory or "
                                 "its temperature (guard.require_gpu_reading = false runs anyway)")
        return
    if not 0 <= used <= total:
        # A nonsense reading (lab notebook, E05) is a meter that cannot be read.
        if cfg.guard.require_gpu_reading:
            raise PreflightError(f"nvidia-smi reports {used:.0f} MiB in use of {total:.0f}, which cannot be right, "
                                 "so nothing could watch the GPU (guard.require_gpu_reading = false runs anyway)")
        return
    if total - used < cfg.guard.min_free_vram_mb:
        raise PreflightError(f"only {total - used:.0f} MiB of GPU memory is free "
                             f"(need {cfg.guard.min_free_vram_mb}): something else is using the GPU")


def refuse_if_stop_file_is_left() -> None:
    """A STOP file in the project folder ends every run at once, so say so before starting one."""
    if (ROOT / "STOP").exists():
        raise PreflightError(f"a file named STOP is in {ROOT} (left from stopping an earlier run?). "
                             "Delete it to run again.")


def preflight(cfg: Config) -> dict[str, Any]:
    """Refuse to start in a state we already know is bad. Returns facts for the log."""
    refuse_if_stop_file_is_left()
    refuse_if_gpu_in_use(cfg)
    refuse_if_gpu_memory_taken(cfg)
    if shutil.which("docker") is None:
        raise PreflightError("docker is not on PATH")
    try:
        built = image_exists(cfg.sandbox)
    except SandboxError as exc:            # Docker did not answer in time
        raise PreflightError(str(exc)) from exc
    if not built:
        raise PreflightError(f"sandbox image {cfg.sandbox.image} is missing: run `python -m paddock sandbox build`")
    host = refuse_if_memory_short(cfg)
    if host["free_disk_gb"] < cfg.guard.min_free_disk_gb:
        raise PreflightError(f"only {host['free_disk_gb']} GB of disk free before starting")
    return {"host_before": host}


def check_model(backend: OllamaBackend, model: str) -> dict[str, Any]:
    """The model must be installed and able to call tools. Asked of the server the run will use."""
    try:
        show = backend.show()
    except BackendError as exc:
        raise PreflightError(f"the model server could not describe model {model!r} "
                             f"(not installed, or the server did not answer): {exc}") from exc
    if "tools" not in (show.get("capabilities") or []):
        raise PreflightError("this model does not support tool calling")
    return {"ollama_version": backend.version(), "model_capabilities": show.get("capabilities"),
            "model_details": show.get("details")}


def load_model(backend: OllamaBackend, abort: threading.Event, cfg: Config, attempts: int = 4) -> dict[str, Any]:
    """Load the model before the first turn, trying again if the model server fails to start.

    Measured on this PC (docs/LAB-NOTEBOOK.md, "Load crashes"): about one load
    in five dies inside the model server with a CUDA error, and the next try
    usually works. So a failed load is retried here, where it costs seconds,
    and not left to end a whole run.

    The load runs in a helper thread so that this function can watch the abort
    flag: loading is when the PC's memory moves fastest, and the watchdog must
    be able to stop it half-way. A second try only starts once the memory of
    the failed one has been handed back.
    """
    failures: list[str] = []
    for attempt in range(1, attempts + 1):
        if abort.is_set():
            break
        started = time.monotonic()
        outcome: list[BaseException | None] = []

        def work() -> None:
            try:
                backend.load()
                outcome.append(None)
            except BaseException as exc:  # noqa: BLE001 - handed to the caller's thread below
                outcome.append(exc)

        worker = threading.Thread(target=work, daemon=True, name="paddock-load")
        worker.start()
        while worker.is_alive() and not abort.is_set():
            worker.join(0.25)
        if not outcome:
            break                          # stopped while loading; the tear-down ends the server
        error = outcome[0]
        if error is None:
            return {"attempts": attempt, "seconds": round(time.monotonic() - started, 1), "failures": failures}
        if not isinstance(error, BackendError):
            raise error
        failures.append(str(error)[:300])
        time.sleep(3.0)
        short = wait_for_memory(cfg.guard, ROOT, 30.0)
        if short:
            raise BackendError(f"the model failed to load and its memory did not come back ({short})")
    if abort.is_set():
        raise LoadStopped("while the model was loading")
    raise BackendError(f"the model did not load in {len(failures)} tries: {failures[-1] if failures else 'stopped'}")


def new_run_dir(label: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or "run"
    base = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}"
    for n in range(1, 1000):
        # Two runs can start within the same second (a campaign whose set-up fails fast).
        path = RUNS / (base if n == 1 else f"{base}-{n}")
        try:
            path.mkdir(parents=True, exist_ok=False)
            return path
        except FileExistsError:
            continue
    raise PreflightError(f"could not create a run folder under {RUNS}")


def wait_for_gpu_to_empty(baseline_mb: float | None, limit_s: float = 30.0) -> dict[str, Any]:
    """After unloading: wait until GPU memory is back near where it was before the model was loaded.

    The lock tells the other agent "the GPU is yours". This looks whether that
    is true before we say it. `emptied` is True (seen to be back), False (still
    occupied after the wait) or None (no reading: nothing was seen either way).
    The lock is released in all three cases, because holding it for ever would
    block the other agent for good; False and None are reported as problems.
    """
    started = time.monotonic()
    used: float | None = None
    while baseline_mb is not None:
        used = host_sample(ROOT).get("vram_used_mb")
        if used is None or used <= baseline_mb + 500 or time.monotonic() - started > limit_s:
            break
        time.sleep(1.0)
    emptied = None if used is None or baseline_mb is None else used <= baseline_mb + 500
    return {"vram_before_mb": baseline_mb, "vram_after_mb": used, "emptied": emptied,
            "waited_s": round(time.monotonic() - started, 1)}


def _hold_ctrl_c() -> tuple[Any, list[float]]:
    """From here on Ctrl+C interrupts nothing. It is noted, and the caller acts on it afterwards.

    Returns what `_restore_ctrl_c` needs (None if nothing was changed) and the
    list that every press is written into. Noted and not thrown away: a
    campaign of runs must still stop when its Ctrl+C happens to arrive during
    one run's tear-down.
    """
    pressed: list[float] = []
    try:
        before = signal.signal(signal.SIGINT, lambda signum, frame: pressed.append(time.monotonic()))
    except (ValueError, OSError):     # not the main thread: Ctrl+C is not delivered here in the first place
        return None, pressed
    return before, pressed


def _restore_ctrl_c(before: Any) -> None:
    if before is not None:
        try:
            signal.signal(signal.SIGINT, before)
        except (ValueError, OSError):
            pass


def run_task(cfg: Config, task: str, project: Path | None = None, label: str = "run", echo: bool = True,
             after: Callable[[DockerSandbox, Path, RunResult], dict[str, Any]] | None = None,
             front: Front | None = None) -> tuple[RunResult, Path]:
    """Run one task. `after` (used by the evals) is called once the model has stopped, box still alive.

    With `front` (chat mode) the one task is replaced by a conversation. The
    set-up before it and the tear-down after it are the same code either way.
    """
    facts = preflight(cfg)
    run_dir = new_run_dir(label)
    log = Transcript(run_dir / "transcript.jsonl", cfg.budget.max_transcript_bytes)
    abort = threading.Event()
    lock = GpuLock(cfg.guard) if cfg.guard.use_gpu_lock else None
    server = (PrivateServer({k: str(v) for k, v in cfg.model.server_env.items()}, run_dir / "server.log")
              if cfg.model.own_server else None)
    backend = OllamaBackend(dataclasses.replace(cfg.model, host=server.host) if server else cfg.model)
    sandbox = DockerSandbox(cfg.sandbox, "paddock-" + run_dir.name,
                            lifetime_s=front.box_lifetime_s if front else cfg.budget.max_wall_s + 900)
    watchdog: Watchdog | None = None
    loop: AgentLoop | None = None
    baseline: Path | None = None
    result = RunResult(reason="setup_failed")
    check: dict[str, Any] | None = None
    model_used = False            # only unload a model that THIS run may have loaded
    gpu_touched = False           # only wait for the GPU to empty if this run put something on it
    vram_baseline: float | None = facts["host_before"].get("vram_used_mb")
    interrupted: BaseException | None = None
    ctrl_c_before: Any = None          # what the tear-down puts back when it is done
    ctrl_c_pressed: list[float] = []   # presses that arrived while Ctrl+C was held
    ctrl_c_held = False
    say = print if echo else (lambda *a, **k: None)

    def fail(reason: str) -> None:
        nonlocal result
        if loop is not None:
            result = loop.result          # keep the turns and counts of the work already done
        result.reason = reason
        try:
            log.event("run_end", reason=reason, steps=result.steps)
        except Exception:  # noqa: BLE001
            pass

    def stop_if_asked(doing: str) -> None:
        """Set-up steps take up to minutes. The STOP file and the watchdog are obeyed between them."""
        if abort.is_set():
            raise LoadStopped(doing)

    try:
        if lock:
            say("taking the GPU lock ...")
            lock.acquire()
            # We hold the GPU lock, so no other run can be alive: any run box still
            # around belongs to a run that was killed. Clear it. Then look again
            # at your Ollama: the first look was before we had the lock.
            stale = remove_leftovers()
            if stale:
                say(f"removed {len(stale)} sandbox(es) left by an earlier run that was killed")
            refuse_if_gpu_in_use(cfg)
            refuse_if_gpu_memory_taken(cfg)
            # The reading taken now, with the lock held, is what "empty again" is compared with later.
            vram_baseline = refuse_if_memory_short(cfg).get("vram_used_mb", vram_baseline)
        # The watchdog starts BEFORE the model is loaded, and looks at memory four
        # times a second until it is: a load takes about 22 GB of virtual memory in
        # a few seconds, and that is the moment a PC gets into trouble.
        # What the watchdog asks at every look. False means the GPU lock was
        # LOST. A lock that an idle chat gave back on purpose is in order:
        # `lent` says so. It only changes under `handover`, the mutex the
        # question is asked under, and it is set BEFORE the lock is released
        # and cleared AFTER it is taken again. So the watchdog can never see
        # "not held" before it can see "on purpose" (review G, N11).
        handover = threading.Lock()
        lent = threading.Event()

        def lock_in_order() -> bool:
            with handover:
                return lent.is_set() or (lock is not None and lock.held())

        watchdog = Watchdog(cfg.guard, abort, log, [run_dir / "STOP", ROOT / "STOP"], ROOT,
                            lock_held=lock_in_order if lock else None,
                            deadline=time.monotonic() + SETUP_LIMIT_S)
        watchdog.poll_s = 0.25
        watchdog.start()
        if server:
            say("starting a private model server ...")
            gpu_touched = True
            server.start()
        stop_if_asked("while the model server was starting")
        facts.update(check_model(backend, cfg.model.model))
        say("loading the model ...")
        model_used = gpu_touched = True
        facts["model_load"] = load_model(backend, abort, cfg)
        watchdog.poll_s = cfg.guard.poll_s
        say("starting the sandbox ...")
        box_started = time.monotonic()
        sandbox.start()
        stop_if_asked("while the sandbox was starting")
        imported: dict[str, Any] = {}
        if project is not None:
            baseline = run_dir / "baseline.tar"
            imported = sandbox.import_tree(project, baseline)
            say(f"copied {imported['files']} files in ({len(imported['skipped'])} left out)")
            stop_if_asked("while the project was copied in")
        log.event("run_start", model=cfg.model.model, task=task, project=str(project) if project else None,
                  config=cfg.as_dict(), facts=facts, imported=imported, sandbox_args=sandbox.run_args())
        toolbox = Toolbox(sandbox, cfg.sandbox, run_dir / "findings.jsonl",
                          num_ctx=int(cfg.model.options.get("num_ctx", 8192)),
                          exclude=front.without_tools if front else ())
        dog = watchdog
        if front is None:
            watchdog.deadline = time.monotonic() + cfg.budget.max_wall_s + 5
            loop = AgentLoop(backend, toolbox, cfg, log, abort, lambda: dog.reason or "stopped")
            say(f"running. To stop it: create the file {run_dir / 'STOP'}")
            result = loop.run(task)
        else:
            # A conversation has no end time. Each message has its own limits
            # (chat.py), and what bounds the session is the box's lifetime.
            watchdog.deadline = None

            def unload() -> str:
                """An idle session gives the GPU back, in the order of a tear-down.

                The model first, then a look whether the GPU's memory really
                came back, and only then the lock: the lock tells the other
                agent that the card is empty. Unlike the tear-down, this keeps
                the lock when the card was not SEEN to be empty. The session is
                still alive and can go on holding it; a tear-down cannot.
                Returns "" when the GPU was handed back, or what stood in the way.
                """
                nonlocal gpu_touched
                kept = ", so the GPU lock is kept" if lock else ""
                backend.unload()
                gpu = wait_for_gpu_to_empty(vram_baseline)
                if gpu.get("emptied") is not True:
                    used = gpu.get("vram_after_mb")
                    return ("the GPU memory could not be read after the unload" if used is None else
                            f"{used:.0f} MiB of GPU memory are still in use after the unload") + kept
                # Both have to agree. The memory reading alone could be fooled by a
                # program that used the GPU at the start and has closed since.
                try:
                    listed = [str(m.get("name")) for m in backend.loaded()]
                except BackendError:
                    return "the model server did not say whether the model is unloaded" + kept
                if listed:
                    return f"the model server still lists {', '.join(listed)[:120]} as loaded" + kept
                if lock:
                    with handover:
                        lent.set()            # given back on purpose: not "the GPU lock was lost"
                    lock.release()
                gpu_touched = False           # nothing of ours is on the card: the tear-down need not wait for it
                return ""

            def model_loaded() -> bool:
                """Asked before every message. True also when the server cannot be asked: the
                message that follows then fails by itself and ends the session in the usual way."""
                try:
                    return any(is_model(m, cfg.model.model) for m in backend.loaded())
                except BackendError:
                    return True

            def reload() -> None:
                """A message after an idle unload: the lock and every check of a start, then its guarded load.

                Any refusal is a PreflightError, which the front end turns into
                "your message was not sent": the session stays open.
                """
                nonlocal gpu_touched, vram_baseline
                try:
                    still_there = any(is_model(m, cfg.model.model) for m in backend.loaded())
                except BackendError:
                    still_there = False
                if still_there and (lock is None or lock.held()):
                    return                    # the unload never happened: the model is there, under our lock
                took = False
                try:
                    if lock and not lock.held():
                        lock.acquire()
                        took = True
                        with handover:
                            lent.clear()      # ours again: from now on "not held" means lost
                    refuse_if_gpu_in_use(cfg)
                    refuse_if_gpu_memory_taken(cfg)
                    vram_baseline = refuse_if_memory_short(cfg).get("vram_used_mb", vram_baseline)
                except (GpuBusy, GpuLockError, PreflightError) as exc:
                    if took and lock:
                        with handover:
                            lent.set()        # not loading after all: the lock goes back at once
                        lock.release()
                    raise PreflightError(str(exc)) from exc
                gpu_touched = True
                dog.poll_s = 0.25             # loading is when memory moves fastest
                try:
                    load_model(backend, abort, cfg)
                finally:
                    dog.poll_s = cfg.guard.poll_s

            session = Session(cfg, backend, toolbox, log, abort, lambda: dog.reason or "stopped", sandbox,
                              run_dir, baseline, unload, reload, model_loaded, lambda: dict(dog.worst),
                              lambda: dog.deadline, box_started + front.box_lifetime_s)
            loop = front.make_loop(session)
            result = front.converse(loop, session)
        if after is not None and sandbox.alive():
            try:
                check = after(sandbox, run_dir, result)
            except Exception as exc:  # noqa: BLE001 - a broken check is a failed check, not a lost run
                check = {"pass": False, "detail": f"the check itself crashed: {type(exc).__name__}: {exc}"[:300]}
    except KeyboardInterrupt as exc:
        # Held from the first statement on. A second press while the lines
        # below are printed would otherwise leave this block as an exception,
        # and the person would get a traceback after the tear-down (review H).
        ctrl_c_before, ctrl_c_pressed = _hold_ctrl_c()
        ctrl_c_held = True
        interrupted = exc
        abort.set()
        fail("aborted: Ctrl+C")
        # Said at once. A tear-down that prints nothing looks like a hang, and
        # a person who thinks so presses Ctrl+C again.
        say("\nCtrl+C: stopping. The changes are saved and everything is cleaned up first. That usually takes "
            "seconds. It can take up to about ten minutes if the sandbox does not answer.\n"
            "Pressing Ctrl+C again changes nothing. Closing the window ends it at once and loses the changes.")
    except LoadStopped as exc:
        fail(f"aborted: {watchdog.reason if watchdog and watchdog.reason else 'stopped'} ({exc})")
    except (GpuBusy, GpuLockError, SandboxError, BackendError, PreflightError) as exc:
        fail(f"setup_failed: {exc}" if loop is None else f"harness_error: {type(exc).__name__}: {exc}"[:400])
    except TranscriptFull:
        fail("transcript_full")
    except Exception as exc:  # noqa: BLE001 - a bug in the harness must still end in a clean tear-down
        fail(f"harness_error: {type(exc).__name__}: {exc}"[:400])
    finally:
        # Tear-down. Every step runs even if the one before it failed, and even
        # if Ctrl+C is pressed again while a step runs (BaseException, not Exception).
        #
        # Since review G a Ctrl+C that arrives while the tear-down runs does
        # not interrupt it. Catching it kept the LATER steps alive, but the step
        # it arrived in was lost, and that step can be the one that saves the
        # person's changes. The press is noted and acted on after the last
        # step. Every step has a time limit of its own, and closing the window
        # still ends everything at once (winjob.py, the box reaper).
        if not ctrl_c_held:
            ctrl_c_before, ctrl_c_pressed = _hold_ctrl_c()
        problems: list[str] = []
        answered = 0                  # how many of the held presses the screen has answered

        def step(name: str, action: Callable[[], Any], show: bool = True) -> Any:
            """One step of the tear-down. Its name is printed first, so that a slow step does not look like a hang."""
            nonlocal interrupted, answered
            if len(ctrl_c_pressed) > answered:
                answered = len(ctrl_c_pressed)
                say("  Ctrl+C seen. The clean-up goes on; it is not stuck.")
            if show:
                say(f"  clean-up: {name} ...")
            try:
                return action()
            except BaseException as exc:  # noqa: BLE001
                problems.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
                if isinstance(exc, KeyboardInterrupt):
                    interrupted = exc
                return None

        changes: dict[str, Any] = {}
        if sandbox.started:
            # The watchdog is still running here on purpose, also after an alarm:
            # it records what the PC does while files the model wrote are read.
            # What PROTECTS the host during this step is the export's own limits
            # (size, file count, time), because the abort flag is already spent.
            changes = step("save changes", lambda: sandbox.export_changes(baseline, run_dir)
                           if sandbox.alive() else {"note": "the sandbox was already gone"}) or {}
        if not step("destroy sandbox", sandbox.destroy) and sandbox.started:
            problems.append("docker did not confirm removing the sandbox " + sandbox.name)
        # Asking the server politely to unload can wait up to a minute behind a
        # load that is still running. After an alarm there is no minute to give:
        # our own server is simply ended, which takes the model with it.
        # And a model that an idle chat already unloaded, with the GPU and the
        # lock handed back, is not touched again: the lock is not ours now.
        if model_used and gpu_touched and not (server and abort.is_set()):
            step("unload model", backend.unload)   # BEFORE the lock goes
        if server:
            step("stop model server", server.stop)
        if watchdog:
            # Stopped only now, so its record covers the whole tear-down, and
            # before the lock goes (a released lock would look like a lost one).
            step("stop watchdog", watchdog.stop, show=False)
        gpu: dict[str, Any] = {}
        if gpu_touched:
            gpu = step("wait for GPU", lambda: wait_for_gpu_to_empty(vram_baseline)) or {}
            if gpu.get("emptied") is False:
                problems.append(f"GPU memory did not return to its starting level ({gpu})")
            elif gpu.get("emptied") is None:
                problems.append("could not see whether the GPU memory came back (no reading from nvidia-smi)")
        if lock:
            step("release GPU lock", lock.release)     # in every case: see wait_for_gpu_to_empty
        summary = {
            "reason": result.reason, "summary": result.summary, "steps": result.steps,
            "gen_tokens": result.gen_tokens, "wall_s": result.wall_s, "tool_calls": result.tool_calls,
            "tool_errors": result.tool_errors, "compactions": result.compactions,
            "changes": changes, "check": check, "gpu_after": gpu, "teardown_problems": problems,
            "watchdog_worst": dict(watchdog.worst) if watchdog else {},
            "watchdog_alarm": watchdog.reason if watchdog else "",
            "watchdog_later_alarms": list(watchdog.later) if watchdog else [],
            "turns": result.turns,
        }
        step("write summary", lambda: (run_dir / "summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"), show=False)
        step("close log", log.close, show=False)
        _restore_ctrl_c(ctrl_c_before)
        if ctrl_c_pressed and interrupted is None:
            interrupted = KeyboardInterrupt()
            say("Ctrl+C was pressed during the clean-up. The clean-up was finished first.")
    if interrupted is not None and after is not None:
        raise KeyboardInterrupt          # let a campaign of runs (the evals) stop, not just this one
    return result, run_dir


def doctor(cfg: Config) -> list[tuple[str, bool, str]]:
    """Read-only health check. (name, ok, detail) per line."""
    rows: list[tuple[str, bool, str]] = []
    backend = OllamaBackend(cfg.model)
    try:
        rows.append(("your Ollama answers", True, "version " + backend.version()))
        loaded = [m.get("name") for m in backend.loaded()]
        rows.append(("no model loaded in it", not loaded, str(loaded)))
        caps = backend.show().get("capabilities") or []
        rows.append(("model installed, has tools", "tools" in caps, ", ".join(caps)))
    except BackendError as exc:
        rows.append(("your Ollama answers", cfg.model.own_server, str(exc)[:120] + " (fine: runs use their own server)"))
    rows.append(("ollama program on PATH", shutil.which("ollama") is not None, ""))
    try:
        OllamaBackend(dataclasses.replace(cfg.model, host=f"http://127.0.0.1:{PRIVATE_PORT}")).version()
        rows.append(("private server port free", False, f"something answers on {PRIVATE_PORT}: a server left by a killed run?"))
    except BackendError:
        rows.append(("private server port free", True, str(PRIVATE_PORT)))
    docker_ok = shutil.which("docker") is not None
    rows.append(("docker on PATH", docker_ok, ""))
    if docker_ok:
        try:
            rows.append(("sandbox image built", image_exists(cfg.sandbox), cfg.sandbox.image))
            left = leftover_containers()
            rows.append(("no leftover sandboxes", not left, ", ".join(left)))
        except SandboxError as exc:
            rows.append(("docker answers", False, str(exc)[:160]))
    host = host_sample(ROOT)
    rows.append(("RAM to load the model", host["free_ram_mb"] >= cfg.guard.min_free_ram_to_start_mb,
                 f"{host['free_ram_mb']} MB free, need {cfg.guard.min_free_ram_to_start_mb}"))
    if "free_commit_mb" in host:
        rows.append(("virtual memory to load it", host["free_commit_mb"] >= cfg.guard.min_free_commit_to_start_mb,
                     f"{host['free_commit_mb']} MB left before Windows' limit, need "
                     f"{cfg.guard.min_free_commit_to_start_mb} (see THREAT-MODEL, 'Memory')"))
    rows.append(("free disk", host["free_disk_gb"] >= cfg.guard.min_free_disk_gb, f"{host['free_disk_gb']} GB"))
    if "vram_used_mb" in host:
        rows.append(("GPU visible", True, f"{host['vram_used_mb']:.0f}/{host['vram_total_mb']:.0f} MiB used, "
                                          f"{host['gpu_temp_c']:.0f} C"))
        free = host["vram_total_mb"] - host["vram_used_mb"]
        rows.append(("GPU memory free for the model", free >= cfg.guard.min_free_vram_mb,
                     f"{free:.0f} MiB free, need {cfg.guard.min_free_vram_mb}"))
    else:
        rows.append(("GPU visible", not cfg.guard.require_gpu_reading,
                     "nvidia-smi gave nothing: a run would be refused" if cfg.guard.require_gpu_reading
                     else "nvidia-smi gave nothing (GPU guards are off)"))
    if cfg.guard.use_gpu_lock:
        lock = GpuLock(cfg.guard)
        try:
            lock.acquire()
            lock.release()
            rows.append(("GPU lock free", True, cfg.guard.gpu_lock_path))
        except Exception as exc:  # noqa: BLE001
            rows.append(("GPU lock free", False, str(exc)[:200]))
    return rows
