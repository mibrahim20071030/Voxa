"""The desktop rules on a pretend screen, and the parts of the clipboard and microphone that need no Windows."""
import numpy as np
import pytest

from voxa.audio import RATE, LevelMeter, Resampler
from voxa.desktop import MASK_KEY, WindowsDesktop, can_copy_format, in_vs_code_terminal
from voxa.types import Target

SHIFT, CTRL, ENTER, WINDOWS, V = 0xA0, 0xA2, 0x0D, 0x5B, 0x56


class FakeScreen:
    def __init__(self, *processes, title="", console=False):
        self.processes = dict(enumerate(processes, 1))  # by window number; 1 is in front
        self.text, self.console = title, console
        self.in_front, self.stuck, self.admin = 1, False, False
        self.held, self.sent, self.brought = [], [], []
        self.fail = None

    def front(self):
        return self.in_front

    def title(self, hwnd):
        return self.text

    def is_console(self, hwnd):
        return self.console

    def process(self, hwnd):
        return self.processes.get(hwnd, "")

    def process_id(self, hwnd):
        return 100 + hwnd

    def refuses_keys(self, hwnd):
        return self.admin

    def bring_to_front(self, hwnd):
        if self.fail:
            raise self.fail
        self.brought.append(hwnd)
        self.in_front = self.in_front if self.stuck else hwnd

    def key_is_down(self, vk):
        return vk in self.held

    def send_keys(self, *strokes):
        self.sent.append(strokes)


class FakeAutomation:
    """Answers with these class names, or None for no answer in time."""

    def __init__(self, names=None):
        self.names, self.asked = names, 0

    def ask(self, question, limit_s):
        self.asked += 1
        return self.names


def desktop(screen, automation=None, sleep=lambda seconds: None):
    return WindowsDesktop(screen, automation or FakeAutomation(), sleep)


def window(hwnd, process):
    return Target(hwnd=hwnd, process=process, app="", is_terminal=False)


# Which window is in front

@pytest.mark.parametrize("names, terminal", [
    (["xterm-helper-textarea"], True),
    (["", "pane-body", "terminal-wrapper"], True),
    (["inputarea monaco-mouse-cursor-text"], False),
    (["native-edit-context"], False),
    (["chat-input", "webview"], True),
    ([], True),
    (None, True),
])
def test_vs_code_counts_as_a_terminal_unless_the_focus_is_surely_in_an_editor(names, terminal):
    target = desktop(FakeScreen("Code.exe"), FakeAutomation(names)).foreground()
    assert target == Target(1, "Code.exe", "VS Code", terminal)


def test_only_vs_code_is_asked_where_its_focus_is():
    automation = FakeAutomation()
    assert not desktop(FakeScreen("WINWORD.EXE"), automation).foreground().is_terminal
    assert automation.asked == 0


def test_a_classic_console_is_a_terminal_whatever_runs_in_it():
    target = desktop(FakeScreen("python.exe", title="claude", console=True)).foreground()
    assert (target.app, target.is_terminal) == ("Claude Code", True)


def test_the_nearest_class_name_decides():
    assert in_vs_code_terminal(["monaco-inputbox", "terminal"]) is False


# Going back to the window

def test_a_window_already_in_front_is_left_as_it_is():
    screen = FakeScreen("WINWORD.EXE")
    assert desktop(screen).activate(window(1, "WINWORD.EXE"))
    assert screen.brought == []


def test_another_window_is_brought_to_the_front():
    screen = FakeScreen("WINWORD.EXE", "chrome.exe")
    assert desktop(screen).activate(window(2, "chrome.exe"))
    assert screen.brought == [2]


@pytest.mark.parametrize("change, target", [
    ({"admin": True}, window(1, "WINWORD.EXE")),
    ({"stuck": True}, window(2, "chrome.exe")),
    ({"fail": OSError()}, window(2, "chrome.exe")),
    ({}, window(9, "chrome.exe")),    # closed
    ({}, window(2, "WINWORD.EXE")),   # closed, and its number now belongs to another app
    ({}, window(0, "")),              # nothing was in front
], ids=["administrator", "stays behind", "keys refused", "closed", "number used again", "none"])
def test_a_window_that_cannot_be_used_is_reported(change, target):
    screen = FakeScreen("WINWORD.EXE", "chrome.exe")
    vars(screen).update(change)
    assert not desktop(screen).activate(target)


# Pressing keys

@pytest.mark.parametrize("process, keys", [
    ("WindowsTerminal.exe", [CTRL, V]), ("Code.exe", [CTRL, V]),
    ("alacritty.exe", [CTRL, SHIFT, V]), ("WezTerm-GUI.exe", [CTRL, SHIFT, V]),
])
def test_paste_uses_the_keys_the_app_knows(process, keys):
    screen = FakeScreen(process)
    desktop(screen).press_paste()
    assert screen.sent == [(*((key, True) for key in keys), *((key, False) for key in reversed(keys)))]


@pytest.mark.parametrize("press", ["press_paste", "press_enter"])
def test_keys_wait_until_the_shortcut_is_released(press):
    screen = FakeScreen("WINWORD.EXE")
    screen.held = [WINDOWS]
    waits = []

    def sleep(seconds):
        assert screen.sent == []
        waits.append(seconds)
        if len(waits) == 3:
            screen.held = []

    getattr(desktop(screen, sleep=sleep), press)()
    assert len(screen.sent) == 1


def test_a_shortcut_that_stays_held_is_released_before_the_paste():
    screen = FakeScreen("WINWORD.EXE")
    screen.held = [WINDOWS]
    desktop(screen).press_enter()
    assert screen.sent == [((MASK_KEY, True), (MASK_KEY, False), (WINDOWS, False)), ((ENTER, True), (ENTER, False))]


# The clipboard

@pytest.mark.parametrize("number, name, expected", [
    (13, "", True), (8, "", True), (15, "", True), (0xC123, "HTML Format", True), (0xC124, "Rich Text Format", True),
    (2, "", False), (14, "", False), (0x0301, "", False), (0xC125, "DataObject", False),
])
def test_text_pictures_and_files_are_kept_and_handles_are_not(number, name, expected):
    assert can_copy_format(number, name) is expected


# The microphone

def tone(hertz, rate, seconds=1.0):
    return np.sin(2 * np.pi * hertz * np.arange(round(rate * seconds)) / rate).astype(np.float32) * 0.5


@pytest.mark.parametrize("rate", [8_000, 44_100, 48_000])
@pytest.mark.parametrize("block", [441, 1000])
def test_other_rates_become_16_khz_without_clicks_between_blocks(rate, block):
    audio, resampler = tone(440, rate), Resampler(rate)
    blocks = [resampler.feed(audio[start:start + block]) for start in range(0, len(audio), block)]
    result = np.concatenate(blocks)
    assert result.dtype == np.float32
    assert abs(len(result) - RATE) <= 2
    middle = result[1000:-1000]
    time = np.arange(len(middle)) / RATE
    waves = np.stack([np.sin(2 * np.pi * 440 * time), np.cos(2 * np.pi * 440 * time)], axis=1)
    fit = waves @ np.linalg.lstsq(waves, middle, rcond=None)[0]
    assert np.max(np.abs(middle - fit)) < 0.01  # one clean tone: no jumps
    assert np.max(np.abs(middle)) == pytest.approx(0.5, abs=0.02)


def test_sound_too_high_for_16_khz_is_removed_instead_of_turned_into_noise():
    assert np.max(np.abs(Resampler(48_000).feed(tone(12_000, 48_000))[500:-500])) < 0.01


def test_the_level_rises_quickly_falls_slowly_and_stays_between_0_and_1():
    meter, loud, quiet = LevelMeter(), np.ones(480, dtype=np.float32), np.zeros(480, dtype=np.float32)
    rising = [meter.update(loud) for _ in range(5)]
    falling = [meter.update(quiet) for _ in range(5)]
    assert rising == sorted(rising) and rising[0] > 0.5 and rising[-1] <= 1
    assert falling == sorted(falling, reverse=True) and 0 < falling[-1] < rising[-1]
    assert LevelMeter().update(np.zeros(0, dtype=np.float32)) == 0
