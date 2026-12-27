"""One running copy. These use real named objects of Windows, under names no other program has."""
import sys
import threading
import uuid
from pathlib import Path

import pytest

from voxa.single import NAME, QUIT, claim, listen

ISS = (Path(__file__).resolve().parents[1] / "packaging" / "voxa.iss").read_text(encoding="utf-8")
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="named events exist only on Windows")


@pytest.fixture
def name():
    return f"Voxa-test-{uuid.uuid4()}"


@windows_only
def test_a_second_start_is_refused_and_the_first_one_told(name):
    told = threading.Event()
    assert claim(name, told.set)
    assert not told.is_set()
    for _ in range(2):  # and again the next time
        assert not claim(name, lambda: pytest.fail("the second one was told"))
        assert told.wait(5)
        told.clear()


@windows_only
def test_other_names_do_not_get_in_the_way(name):
    assert claim(name, lambda: None) and claim(name + "2", lambda: None)


@windows_only
def test_the_installer_can_ask_voxa_to_quit(name):
    import ctypes

    asked = threading.Event()
    listen(name, asked.set)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenEventW.restype = ctypes.c_void_p
    event = ctypes.c_void_p(kernel32.OpenEventW(0x0002, False, name))  # the same call as in voxa.iss
    assert event and kernel32.SetEvent(event)
    assert asked.wait(5)


def test_the_installer_uses_the_same_names():
    assert f"RunningMutex = '{NAME}';" in ISS
    assert f"QuitEvent = '{QUIT}';" in ISS
