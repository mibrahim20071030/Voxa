"""The local model's server: started safely, restarted once, and always stopped. No model is loaded here."""
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from voxa.types import ModelError
from voxa.writing import server
from voxa.writing.local import LocalModel

ROOT = Path(__file__).resolve().parent.parent
only_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows jobs")


class FakeProcess:
    def __init__(self, dies: bool = False):
        self.alive, self.stopped = not dies, False

    def running(self) -> bool:
        return self.alive

    def stop(self) -> None:
        self.alive, self.stopped = False, True


class Computer:
    """Starts pretend servers. The first `dying` of them die at once."""

    def __init__(self, folder: Path, dying: int = 0):
        self.dying, self.ready, self.now = dying, True, 0.0
        self.launches: list[tuple[list[str], dict[str, str]]] = []
        self.processes: list[FakeProcess] = []
        self.on_wait = lambda: None
        self.program, self.model_file = folder / "llama-server.exe", folder / "model.gguf"
        self.program.touch()
        self.model_file.touch()
        self.server = server.LocalServer(
            post=None, program=self.program, model_file=self.model_file, launch=self.launch,
            healthy=lambda url: self.ready, clock=lambda: self.now, wait=self.wait,
        )

    def launch(self, command, environment) -> FakeProcess:
        self.launches.append((command, environment))
        self.processes.append(FakeProcess(dies=len(self.launches) <= self.dying))
        return self.processes[-1]

    def wait(self, seconds: float) -> None:
        self.now += seconds
        self.on_wait()


@pytest.fixture
def computer(tmp_path):
    return Computer(tmp_path)


def test_the_server_listens_only_on_this_laptop_and_its_token_is_not_in_the_command(computer, monkeypatch):
    monkeypatch.setenv("LLAMA_ARG_TOOLS", "all")
    assert isinstance(computer.server.model(), LocalModel)
    [(command, environment)] = computer.launches
    assert command[command.index("--host") + 1] == "127.0.0.1"
    token = environment["LLAMA_API_KEY"]
    assert len(token) >= 32
    assert token not in " ".join(command)
    assert "LLAMA_ARG_TOOLS" not in environment


def test_a_running_server_is_used_again(computer):
    computer.server.model()
    computer.server.model()
    assert len(computer.launches) == 1


def test_a_server_that_died_is_started_again_with_a_new_token(computer):
    computer.server.model()
    computer.processes[0].alive = False
    computer.server.model()
    tokens = {environment["LLAMA_API_KEY"] for _, environment in computer.launches}
    assert len(tokens) == 2


def test_a_server_that_dies_while_starting_gets_one_more_try(tmp_path):
    computer = Computer(tmp_path, dying=1)
    computer.server.model()
    assert len(computer.launches) == 2


def test_a_server_that_keeps_dying_is_given_up(tmp_path):
    computer = Computer(tmp_path, dying=99)
    with pytest.raises(ModelError):
        computer.server.model()
    assert len(computer.launches) == 2


def test_a_server_that_never_gets_ready_is_stopped(computer):
    computer.ready = False
    with pytest.raises(ModelError):
        computer.server.model()
    assert [process.stopped for process in computer.processes] == [True]


@pytest.mark.parametrize("name", ["program", "model_file"])
def test_missing_files_are_a_plain_error(computer, name):
    getattr(computer, name).unlink()
    with pytest.raises(ModelError, match="not on this laptop"):
        computer.server.model()
    assert computer.launches == []


def test_a_program_windows_refuses_is_a_plain_error(computer, monkeypatch):
    def refuse(command, environment):
        raise OSError("private path")

    monkeypatch.setattr(computer.server, "_launch", refuse)
    with pytest.raises(ModelError) as caught:
        computer.server.model()
    assert "private path" not in str(caught.value)


def test_stopping_while_the_model_loads_does_not_wait_for_it(computer):
    computer.ready = False
    stoppers = []

    def stop_once():
        if not stoppers:
            stoppers.append(threading.Thread(target=computer.server.stop))
            stoppers[0].start()
            while computer.server._stops == 0:
                pass

    computer.on_wait = stop_once
    with pytest.raises(ModelError, match="stopped"):
        computer.server.model()
    stoppers[0].join(5)
    assert not stoppers[0].is_alive()
    assert computer.now < 1
    assert [process.stopped for process in computer.processes] == [True]


def test_the_server_can_start_again_after_a_stop(computer):
    computer.server.model()
    computer.server.stop()
    assert computer.processes[0].stopped
    computer.server.model()
    assert computer.processes[1].running()


def test_start_returns_at_once_and_loads_in_the_background(computer):
    loading, go_on = threading.Event(), threading.Event()
    computer.ready = False

    def hold():
        loading.set()
        go_on.wait(5)
        computer.ready = True

    computer.on_wait = hold
    computer.server.start()
    assert loading.wait(5)  # `start` came back while the model was still loading
    go_on.set()
    computer.server.model()
    assert len(computer.launches) == 1


SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


def open_process(pid: int):
    """A handle that keeps `pid` from being reused, and a function that says whether it ended within 10 s."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x100000, False, pid)  # 0x100000 = SYNCHRONIZE, enough to wait for it
    assert handle

    def ended() -> bool:
        result = kernel32.WaitForSingleObject(handle, 10_000)
        kernel32.CloseHandle(handle)
        return result == 0

    return ended


@only_windows
def test_stopping_ends_the_real_program():
    process = server.WindowsProcess(SLEEP, server.environment("not-a-real-token"))
    assert process.running()
    process.stop()
    assert not process.running()
    process.stop()  # twice is fine


@only_windows
def test_the_program_ends_when_voxa_crashes():
    voxa = (
        "import os, sys\n"
        "from voxa.writing import server\n"
        f"process = server.WindowsProcess({SLEEP!r}, server.environment('not-a-real-token'))\n"
        "print(process.pid, flush=True)\n"
        "sys.stdin.readline()\n"
        "os._exit(1)\n"  # no clean-up code runs, as in a crash
    )
    with subprocess.Popen([sys.executable, "-c", voxa], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as app:
        ended = open_process(int(app.stdout.readline()))
        app.communicate("\n", timeout=10)
    assert ended()
