"""The desktop rules on a pretend screen, and the parts of the clipboard and microphone that need no Windows."""
import json
import struct
import sys
import time
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

import voxa.audio
import voxa.desktop
from voxa.audio import RATE, LevelMeter, MicrophoneRecorder, Resampler
from voxa.desktop import MASK_KEY, WindowsClipboard, WindowsDesktop, can_copy_format, in_vs_code_terminal
from voxa.selection import MAX_CHARS
from voxa.types import Target, VoxaError

SHIFT, CTRL, ENTER, WINDOWS, C, V = 0xA0, 0xA2, 0x0D, 0x5B, 0x43, 0x56


class FakeScreen:
    def __init__(self, *processes, title="", console=False):
        self.processes = dict(enumerate(processes, 1))  # by window number; 1 is in front
        self.text, self.console = title, console
        self.in_front, self.stuck, self.admin = 1, False, False
        self.held, self.sent, self.brought = [], [], []
        self.fail, self.frozen = None, False

    def reacts(self, hwnd, limit_s):
        return not self.frozen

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


def vs_code_note(**changes):
    """What VS Code adds to a copy, in Chromium's format."""
    note = json.dumps({"version": 1, "isFromEmptySelection": False, "multicursorText": None} | changes)
    parts = [struct.pack("<I", len(part)) + part.encode("utf-16-le") + bytes(len(part) % 2 * 2)
             for part in ("vscode-editor-data", note)]
    body = struct.pack("<I", 1) + b"".join(parts)
    return struct.pack("<I", len(body)) + body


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


def test_nothing_is_pressed_when_another_window_comes_to_the_front_while_a_key_is_held():
    screen = FakeScreen("WINWORD.EXE", "cmd.exe")
    found = desktop(screen, sleep=lambda seconds: vars(screen).update(held=[], in_front=2))
    assert found.activate(window(1, "WINWORD.EXE"))
    for press in (found.press_paste, found.press_enter):
        screen.held, screen.in_front = [WINDOWS], 1
        with pytest.raises(OSError):
            press()
    assert screen.sent == []


def test_a_frozen_app_is_reported_so_the_old_clipboard_does_not_come_back_too_early():
    screen = FakeScreen("WINWORD.EXE")
    screen.frozen = True
    with pytest.raises(OSError):
        desktop(screen).press_paste()


# Finding the highlighted text through UI Automation

def test_an_app_that_was_just_opened_is_asked_again(monkeypatch):
    monkeypatch.setattr(voxa.desktop, "READY_PAUSE_S", 0)
    frame, answers = FakeControl(name="View"), []
    automation = FocusOn(FakeControl(["old words"]))
    automation.GetFocusedControl = lambda: answers.pop(0) if answers else automation.control
    found = desktop(FakeScreen("chrome.exe"), automation)
    answers += [frame, frame]
    assert found.selection(window(1, "chrome.exe")) == "old words"
    answers += [frame] * 100
    with pytest.raises(VoxaError, match="in time"):
        found.selection(window(1, "chrome.exe"))


class TooSlow:
    def ask(self, question, limit_s):
        raise TimeoutError


def test_an_app_that_does_not_answer_in_time_is_not_taken_for_nothing_highlighted():
    with pytest.raises(VoxaError, match="in time"):
        desktop(FakeScreen("WINWORD.EXE"), TooSlow()).selection(window(1, "WINWORD.EXE"))


def test_vs_code_that_does_not_say_where_its_focus_is_counts_as_a_terminal():
    assert desktop(FakeScreen("Code.exe"), TooSlow()).foreground().is_terminal

class FakePiece:
    def __init__(self, text):
        self.text = text

    def GetText(self, most):
        return self.text[:most]


class FakeControl:
    """A control that belongs to window 1. `highlighted` is None when it does not know about text."""

    def __init__(self, highlighted=None, parent=None, password=False, process_id=101, name=""):
        self.highlighted, self.parent, self.IsPassword = highlighted, parent, password
        self.ProcessId, self.ClassName = process_id, name

    def GetPattern(self, pattern_id):
        assert not self.IsPassword, "a password field was read"
        return None if self.highlighted is None else self

    def GetSelection(self):
        return [FakePiece(text) for text in self.highlighted]

    def GetParentControl(self):
        return self.parent


class FocusOn:
    """UI Automation with the focus on this control."""

    class PatternId:
        TextPattern = 10014

    def __init__(self, control):
        self.control = control

    def GetFocusedControl(self):
        return self.control

    def ask(self, question, limit_s):
        return question(self)


@pytest.mark.parametrize("control, expected", [
    (FakeControl(["old words"]), "old words"),
    (FakeControl(["one", "", "two"]), "one\ntwo"),
    (FakeControl([]), ""),
    (FakeControl(parent=FakeControl(parent=FakeControl(["old words"]))), "old words"),
    (FakeControl(), None),
    (None, None),
    (FakeControl(["old words"], process_id=999), None),
    (FakeControl(parent=FakeControl(["old words"], process_id=999)), None),
    (FakeControl(["secret"], password=True), ""),
    (FakeControl(parent=FakeControl(["secret"], password=True)), ""),
], ids=["text", "pieces", "nothing", "parent", "no text", "no focus", "other app", "other app outside", "password",
        "inside a password"])
def test_the_focused_control_or_what_it_sits_in_says_what_is_highlighted(control, expected):
    assert desktop(FakeScreen("WINWORD.EXE"), FocusOn(control)).selection(window(1, "WINWORD.EXE")) == expected


def test_highlighted_text_that_is_too_long_is_an_error():
    automation = FocusOn(FakeControl(["a" * MAX_CHARS, "b"]))
    with pytest.raises(VoxaError, match="too long"):
        desktop(FakeScreen("WINWORD.EXE"), automation).selection(window(1, "WINWORD.EXE"))


# Finding it with a copy in VS Code

USERS, OLD_WORDS = "copied earlier", "old words"
COPY = ((CTRL, True), (C, True), (C, False), (CTRL, False))


class FakeVsCode(FakeScreen):
    """VS Code, the clipboard and the clock. VS Code copies `delay` seconds after Ctrl + C, or never when it is None."""

    def __init__(self, delay=0.02, note=None, **changes):
        super().__init__("Code.exe", "chrome.exe")
        self.delay, self.note = delay, vs_code_note() if note is None else note
        self.now, self.events = 0.0, []
        self.content, self.changes, self.copied_in = USERS, 1, 0
        self.restores, self.busy, self.read_error = 0, 0, None
        self.focus = FakeControl(name="native-edit-context")
        vars(self).update(changes)

    # Time
    def sleep(self, seconds):
        self.now += seconds
        for event in [event for event in self.events if event[0] <= self.now]:
            self.events.remove(event)
            event[1]()

    def later(self, delay, what):
        self.events.append((self.now + delay, what))

    # Keys
    def send_keys(self, *strokes):
        super().send_keys(*strokes)
        if self.delay is not None:
            self.later(self.delay, lambda: self.copy(OLD_WORDS, 1))

    # The clipboard
    def copy(self, text, hwnd):
        self.content, self.copied_in, self.changes = text, hwnd, self.changes + 1

    def snapshot(self):
        return self.content

    def restore(self, snapshot):
        self.restores += 1
        if self.busy:
            self.busy -= 1
            raise VoxaError("Another app is using the clipboard.")
        self.copy(snapshot, 0)

    def read_copy(self):
        if self.read_error:
            raise self.read_error
        return self.content, self.note

    def sequence(self):
        return self.changes

    def owner(self):
        return self.copied_in

    # What the user does
    def find(self, target=None):
        """The answer, once the clean-up on the other thread is done too."""
        found = WindowsDesktop(self, FocusOnVsCode(self), self.sleep, self, lambda: self.now)
        answer = found.selection(target or window(1, "Code.exe"))
        assert found._copying.acquire(timeout=5)
        return answer


class FocusOnVsCode(FocusOn):
    def __init__(self, app):
        self.app = app

    def GetFocusedControl(self):
        return self.app.focus


def test_vs_code_is_copied_from_and_the_clipboard_comes_back():
    app = FakeVsCode()
    assert app.find() == OLD_WORDS
    assert (app.sent, app.content) == ([COPY], USERS)


def test_the_whole_line_vs_code_copies_with_nothing_highlighted_is_ignored():
    app = FakeVsCode(note=vs_code_note(isFromEmptySelection=True))
    assert app.find() is None
    assert (app.sent, app.content) == ([COPY], USERS)


def test_a_blank_answer_from_vs_codes_editor_is_not_believed():
    app = FakeVsCode(focus=FakeControl([], name="native-edit-context"))
    assert app.find() == OLD_WORDS
    assert (app.sent, app.content) == ([COPY], USERS)


def test_a_password_in_vs_code_is_never_copied():
    app = FakeVsCode(focus=FakeControl([], password=True, name="monaco-inputbox"))
    assert app.find() == ""
    assert app.sent == []


def find_too_slow(app):
    with pytest.raises(VoxaError, match="in time"):
        app.find()


def test_a_frozen_vs_code_is_not_taken_for_nothing_highlighted():
    app = FakeVsCode(delay=None, frozen=True)
    find_too_slow(app)
    assert app.content == USERS


def test_a_late_copy_is_not_used_but_the_clipboard_still_comes_back():
    app = FakeVsCode(delay=1.0)
    assert app.find() is None
    assert (app.now >= 1.0, app.content) == (True, USERS)


def test_without_a_copy_the_clipboard_is_left_alone():
    app = FakeVsCode(delay=None)
    assert app.find() is None
    assert (app.content, app.restores) == (USERS, 0)


@pytest.mark.parametrize("change", [{"read_error": OSError()}, {"busy": 2}], ids=["reading fails", "clipboard busy"])
def test_the_clipboard_comes_back_after_an_error(change):
    app = FakeVsCode(**change)
    if "read_error" in change:
        find_too_slow(app)
    else:
        assert app.find() == OLD_WORDS
    assert app.content == USERS


def test_what_another_app_copies_meanwhile_stays():
    app = FakeVsCode(delay=None)
    app.later(0.1, lambda: app.copy("from the browser", 2))
    assert app.find() is None
    assert app.content == "from the browser"


def test_what_the_user_copies_by_hand_after_the_time_is_up_stays():
    app = FakeVsCode(delay=None)
    app.later(1.0, lambda: app.held.append(CTRL))
    app.later(1.1, lambda: app.copy("by hand", 1))
    assert app.find() is None
    app.sleep(1)
    assert app.content == "by hand"


def test_the_copy_waits_until_the_shortcut_is_released():
    app = FakeVsCode(held=[SHIFT])
    app.later(0.1, app.held.clear)
    assert app.find() == OLD_WORDS
    assert app.sent == [COPY]


def test_nothing_is_pressed_when_the_shortcut_stays_held():
    app = FakeVsCode(held=[SHIFT])
    find_too_slow(app)
    assert app.sent == []


@pytest.mark.parametrize("change", [
    {"focus": FakeControl(name="xterm-helper-textarea")}, {"focus": FakeControl(name="webview")}, {"focus": None},
    {"in_front": 2}, {"now": 0.9}, {"held": [SHIFT]}, {"changes": 9},
], ids=["terminal", "not sure", "no focus", "other window", "too late", "key pressed", "clipboard changed"])
def test_ctrl_c_is_not_pressed_when_something_changed_just_before(change):
    app = FakeVsCode()
    title = app.title

    def change_everything(hwnd):  # while the focus is being checked again
        vars(app).update(change)
        return title(hwnd)

    app.title = change_everything
    if {"focus", "in_front"} & set(change):  # before that check
        app.snapshot = lambda: vars(app).update(change)
    find_too_slow(app)
    assert app.sent == []


@pytest.mark.parametrize("target", [
    Target(1, "Code.exe", "VS Code", True), Target(1, "WindowsTerminal.exe", "Terminal", True),
    window(1, "WINWORD.EXE"),
], ids=["terminal in VS Code", "terminal", "Word"])
def test_only_the_editor_of_vs_code_is_ever_sent_ctrl_c(target):
    app = FakeVsCode()
    assert app.find(target) is None
    assert app.sent == []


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


# The clipboard, with pretend Windows calls

def test_the_most_useful_formats_are_saved_even_when_the_app_is_slow(monkeypatch):
    formats, read, now = [8, 49161, 49162, 13], [], [0.0]
    names = {49161: "Biff12", 49162: "HTML Format"}
    api = SimpleNamespace(EnumClipboardFormats=lambda number: (formats + [0])[formats.index(number) + 1 if number else 0])

    def slow_read(number):
        read.append(number)
        now[0] += 0.4
        return b"%d" % number

    monkeypatch.setattr(voxa.desktop, "user32", lambda: api)
    monkeypatch.setattr(voxa.desktop, "_open_clipboard", nullcontext)
    monkeypatch.setattr(voxa.desktop, "_format_name", lambda number: names.get(number, ""))
    monkeypatch.setattr(voxa.desktop, "_read_format", slow_read)
    monkeypatch.setattr(voxa.desktop.time, "monotonic", lambda: now[0])
    assert WindowsClipboard().snapshot() == [(49162, b"49162"), (13, b"13")]
    assert sorted(read) == [13, 49162]


def test_one_refused_format_does_not_lose_the_others(monkeypatch):
    written = []

    def write(number, data):
        if number == 1:
            raise OSError
        written.append(number)

    monkeypatch.setattr(voxa.desktop, "user32", lambda: SimpleNamespace(
        EmptyClipboard=lambda: True, RegisterClipboardFormatW=lambda name: 50_000 + len(name)))
    monkeypatch.setattr(voxa.desktop, "_open_clipboard", nullcontext)
    monkeypatch.setattr(voxa.desktop, "_write_format", write)
    WindowsClipboard().restore([(1, b"a"), (13, b"b")])
    assert 13 in written


# A microphone that goes away

def test_a_microphone_without_sound_is_reported_once_and_a_stopped_one_is_not(monkeypatch):
    monkeypatch.setattr(voxa.audio, "LOOK_EVERY_S", 0.001)
    recorder, lost = MicrophoneRecorder(), []
    recorder.on_lost = lambda: lost.append(True)
    recorder._stream = stream = object()
    recorder._watch(stream, [time.monotonic() - 60])
    assert lost == [True]
    recorder._stream = None
    recorder._watch(stream, [time.monotonic() - 60])
    assert lost == [True]


def test_a_sound_system_that_does_not_start_gives_a_plain_message(monkeypatch):
    class Broken:
        def find_spec(self, name, *_):
            if name == "sounddevice":
                raise RuntimeError("PortAudio did not start")

    monkeypatch.delitem(sys.modules, "sounddevice", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Broken(), *sys.meta_path])
    with pytest.raises(VoxaError, match="sound system"):
        MicrophoneRecorder().microphones()
