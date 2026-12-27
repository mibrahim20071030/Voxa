"""Keeps Voxa to one running copy, and lets the installer ask it to quit.

Both use named objects of Windows, which disappear with the program that made them, even after a crash.
packaging/voxa.iss uses the same names.
"""
import sys
import threading
from collections.abc import Callable

NAME = "Voxa"
QUIT = "Voxa.quit"  # the installer sets this before it changes Voxa's files

ALREADY_EXISTS = 183
FOREVER = ANY_PROGRAM = 0xFFFFFFFF


def claim(name: str, on_second_start: Callable[[], None]) -> bool:
    """False when Voxa already runs, after telling that one to show its window.

    `on_second_start` runs on another thread, each time Voxa is started again.
    """
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = _kernel32()
    show = kernel32.CreateEventW(None, False, False, f"{name}.show")  # before the mutex, so a second start always finds it
    mutex = kernel32.CreateMutexW(None, False, name)
    if mutex and ctypes.get_last_error() != ALREADY_EXISTS:
        _watch(show, on_second_start)
        return True
    ctypes.WinDLL("user32").AllowSetForegroundWindow(ANY_PROGRAM)  # else Windows only flashes the other one's button
    kernel32.SetEvent(show)
    kernel32.CloseHandle(show)
    kernel32.CloseHandle(mutex)
    return False


def listen(name: str, on_signal: Callable[[], None]) -> None:
    """Call `on_signal`, on another thread, each time a program sets the event with this name."""
    if sys.platform == "win32":
        _watch(_kernel32().CreateEventW(None, False, False, name), on_signal)


def _watch(event: int | None, on_signal: Callable[[], None]) -> None:
    def wait() -> None:
        while kernel32.WaitForSingleObject(event, FOREVER) == 0:
            on_signal()

    kernel32 = _kernel32()
    if event:
        threading.Thread(target=wait, name="voxa-signal", daemon=True).start()


def _kernel32():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CreateEventW.restype = kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.SetEvent.argtypes = kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32
