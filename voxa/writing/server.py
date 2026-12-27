"""Runs llama.cpp's llama-server, which holds the writing model on this laptop.

It listens on 127.0.0.1 only, on a free port, and wants a random token, so no other computer can use it and other
programs on this one cannot ask it anything. Windows stops it together with Voxa, even after a crash.
"""
import http.client
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from voxa.paths import data_folder
from voxa.types import ModelError
from voxa.writing.base import THIS_LAPTOP, LanguageModel, Post, opener_for, post_json
from voxa.writing.local import LocalModel

MODEL_FILE = "Qwen3.5-4B-Q4_K_M.gguf"  # in data_folder() / "models"
PROGRAM_FILE = "llama-server.exe"  # in data_folder() / "llama", with its DLL files next to it

START_TIMEOUT_S = 60  # reading 2.7 GB from a cold disk takes a while
CHECK_EVERY_S = 0.1
TRIES = 2  # one start, and one more if it dies

# The 8 GB GPU also holds the speech model (about 1.6 GB) and draws the screen (about 1 GB), so about 5 GB is free.
# The model takes about 2.7 GB and its context about 0.3 GB, plus some work space.
OPTIONS = (
    "--ctx-size", "8192",  # about 6,000 words for the instructions, the text and the answer together
    "--parallel", "1",  # one user, so one request at a time; more would split the context
    "--gpu-layers", "auto",  # everything on the GPU when it fits, and part on the processor when it does not
    "--fit", "on", "--fit-target", "1024",  # keep 1 GB of the GPU free for the screen and the speech model's work
    "--cache-ram", "0",  # the default keeps up to 8 GB of old requests in memory
    "--ctx-checkpoints", "4",  # the default of 32 costs memory that only long chats need
    "--offline", "--no-webui", "--no-slots", "--log-disable",  # no downloads, no web page, no view of the texts
)


class Process(Protocol):
    def running(self) -> bool: ...
    def stop(self) -> None: ...


Launch = Callable[[list[str], dict[str, str]], Process]  # command, environment


class LocalServer:
    """Give `model` to the Writer. `start` is optional: it loads the model early, so the first use is quick."""

    def __init__(self, post: Post = post_json, *, program: Path | None = None, model_file: Path | None = None,
                 launch: Launch | None = None, healthy: Callable[[str], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic, wait: Callable[[float], None] = time.sleep):
        self._post, self._program, self._model_file = post, program, model_file
        self._launch, self._healthy = launch or WindowsProcess, healthy or is_healthy
        self._clock, self._wait = clock, wait
        self._lock = threading.Lock()  # held while starting, so two callers never start two servers
        self._stops = 0  # a start that sees this change gives up, so stopping never waits for the model to load
        self._process: Process | None = None
        self._url = self._token = ""

    def start(self) -> None:
        """Load the model in the background. A failure shows up at the first use instead."""
        threading.Thread(target=self._start_quietly, args=(self._stops,), name="voxa-writing-model", daemon=True).start()

    def model(self) -> LanguageModel:
        """The running model. Starts it when needed and waits until it is ready. Raises ModelError."""
        return self._running_model(self._stops)

    def stop(self) -> None:
        """Stop the server and free the GPU. A later `model` or `start` starts it again."""
        self._stops += 1
        with self._lock:
            self._drop()

    def _start_quietly(self, stops: int) -> None:
        try:
            self._running_model(stops)
        except ModelError:
            pass

    def _running_model(self, stops: int) -> LanguageModel:
        with self._lock:
            if self._process is None or not self._process.running():
                self._start(stops)
            return LocalModel(self._url, self._token, self._post)

    def _start(self, stops: int) -> None:
        program = self._program or data_folder() / "llama" / PROGRAM_FILE
        model_file = self._model_file or data_folder() / "models" / MODEL_FILE
        if not program.is_file() or not model_file.is_file():
            raise ModelError("The writing model is not on this laptop yet, so choose another one on the Models page.")
        for _ in range(TRIES):
            self._drop()
            self._check_not_stopped(stops)
            self._launch_one(program, model_file)
            if self._wait_until_ready(stops):
                return
        self._drop()
        raise ModelError("The writing model on this laptop keeps stopping, so close apps that use the GPU and try again.")

    def _launch_one(self, program: Path, model_file: Path) -> None:
        port, self._token = free_port(), secrets.token_urlsafe(32)
        self._url = f"http://{THIS_LAPTOP}:{port}"
        try:
            self._process = self._launch(command(program, model_file, port), environment(self._token))
        except OSError:
            raise ModelError("Windows could not start the writing model, so restart Voxa and try again.") from None

    def _wait_until_ready(self, stops: int) -> bool:
        """False when the server died."""
        end = self._clock() + START_TIMEOUT_S
        while self._clock() < end:
            self._check_not_stopped(stops)
            ready = self._healthy(self._url)
            if not self._process.running():  # checked last, so an answer from another program does not count
                return False
            if ready:
                return True
            self._wait(CHECK_EVERY_S)
        self._drop()
        raise ModelError("The writing model on this laptop took too long to start, so try again.")

    def _check_not_stopped(self, stops: int) -> None:
        if self._stops != stops:
            self._drop()
            raise ModelError("The writing model was stopped, so try again.")

    def _drop(self) -> None:
        if self._process is not None:
            self._process.stop()
        self._process = None


def command(program: Path, model_file: Path, port: int) -> list[str]:
    return [str(program), "--model", str(model_file), "--host", THIS_LAPTOP, "--port", str(port), *OPTIONS]


def environment(token: str) -> dict[str, str]:
    """The token goes here, because other programs can read a command line. Other llama.cpp settings are dropped."""
    kept = {name: value for name, value in os.environ.items() if not name.upper().startswith("LLAMA_")}
    return {**kept, "LLAMA_API_KEY": token}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind((THIS_LAPTOP, 0))
        return probe.getsockname()[1]


def is_healthy(url: str) -> bool:
    """llama-server answers 503 here while it loads the model, and 200 when it is ready."""
    try:
        with opener_for(url).open(f"{url}/health", timeout=1) as answer:
            return answer.status == 200
    except (OSError, http.client.HTTPException):
        return False


class WindowsProcess:
    """A hidden program in a Windows job. When Voxa ends in any way, Windows closes the job and ends the program."""

    def __init__(self, arguments: list[str], environment: dict[str, str]):
        if sys.platform != "win32":
            raise OSError("this needs Windows")
        self._job = _job_that_ends_its_programs()
        try:
            self._process = subprocess.Popen(
                arguments, env=environment, cwd=Path(arguments[0]).parent, creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            _put_in_job(self._job, self._process)
        except OSError:
            _kernel32().CloseHandle(self._job)
            raise
        self.pid = self._process.pid

    def running(self) -> bool:
        return self._process.poll() is None

    def stop(self) -> None:
        """Ends the program and waits a moment, so its GPU memory is free again."""
        if self._job:
            _kernel32().CloseHandle(self._job)
            self._job = 0
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            pass


def _kernel32():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _job_that_ends_its_programs() -> int:
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER), ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("Basic", Basic), ("IoInfo", ctypes.c_ulonglong * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    limits.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):  # 9 = extended limits
        error = ctypes.WinError(ctypes.get_last_error())
        kernel32.CloseHandle(job)
        raise error
    return job


def _put_in_job(job: int, process: subprocess.Popen) -> None:
    import ctypes

    if not _kernel32().AssignProcessToJobObject(job, int(process._handle)):
        error = ctypes.WinError(ctypes.get_last_error())
        process.kill()  # better no writing model than one that outlives Voxa
        raise error
