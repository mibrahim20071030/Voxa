"""Layer 1, basic dictation: press the shortcut, talk, press again, and the words land where you started."""
from dataclasses import replace

import numpy as np
import pytest

from voxa.controller import Controller
from voxa.desktop import app_name, is_terminal
from voxa.paste import PasteResult, paste
from voxa.shortcuts import ShortcutMatcher
from voxa.types import Mode, ModelError, Phase, Settings, Target, VoxaError

TERMINAL = Target(hwnd=1, process="WindowsTerminal.exe", app="Claude Code", is_terminal=True)
WORD = Target(hwnd=2, process="WINWORD.EXE", app="Word", is_terminal=False)
TERMINALS = ["WindowsTerminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "OpenConsole.exe",
             "wezterm-gui.exe", "alacritty.exe"]


# Shortcuts. "+Left Ctrl" means the key goes down, "-Left Ctrl" means it is released.

def fired(*steps, matcher=None):
    """Press and release the keys in order and return the actions that ran."""
    matcher = matcher or default_shortcuts()
    actions = [matcher.feed(step[1:], step[0] == "+") for step in steps]
    return [action for action in actions if action is not None]


def default_shortcuts():
    return ShortcutMatcher({"dictate": Settings().dictate_keys, "write": Settings().write_keys})


@pytest.mark.parametrize("steps, action", [
    (["+Left Ctrl", "+Left Windows", "-Left Ctrl", "-Left Windows"], "dictate"),
    (["+Left Windows", "+Left Ctrl", "-Left Windows", "-Left Ctrl"], "dictate"),
    (["+Left Ctrl", "+Right Windows", "-Right Windows", "-Left Ctrl"], "dictate"),
    (["+Left Ctrl", "+Left Shift", "+Left Alt", "-Left Alt", "-Left Shift", "-Left Ctrl"], "write"),
    (["+Left Alt", "+Right Shift", "+Left Ctrl", "-Left Alt", "-Right Shift", "-Left Ctrl"], "write"),
    pytest.param(["+Left Ctrl", "+Left Ctrl", "+Left Windows", "+Left Windows", "+Left Windows",
                  "-Left Windows", "-Left Ctrl"], "dictate", id="keys held down, so Windows repeats them"),
])
def test_each_default_shortcut_runs_its_action_once(steps, action):
    assert fired(*steps) == [action]


@pytest.mark.parametrize("steps", [
    pytest.param(["+Left Ctrl", "-Left Ctrl"], id="only one of the keys"),
    pytest.param(["+Right Ctrl", "+Left Windows", "-Left Windows", "-Right Ctrl"], id="Right Ctrl for dictate"),
    pytest.param(["+Right Ctrl", "+Left Shift", "+Left Alt", "-Left Alt", "-Left Shift", "-Right Ctrl"],
                 id="Right Ctrl for write"),
    pytest.param(["+Left Ctrl", "+Right Alt", "+Left Shift", "-Left Shift", "-Right Alt", "-Left Ctrl"],
                 id="AltGr with Shift"),
    pytest.param(["+Left Ctrl", "+Left Windows", "+D", "-D", "-Left Windows", "-Left Ctrl"],
                 id="Ctrl + Windows + D belongs to Windows"),
    pytest.param(["+Left Ctrl", "+Left Windows", "+Left Shift", "-Left Shift", "-Left Windows", "-Left Ctrl"],
                 id="extra Shift with dictate"),
    pytest.param(["+Left Ctrl", "+Left Shift", "+Left Alt", "+Left Windows",
                  "-Left Windows", "-Left Alt", "-Left Shift", "-Left Ctrl"], id="extra Windows with write"),
])
def test_other_key_combinations_run_nothing(steps):
    assert fired(*steps) == []


def test_a_shortcut_runs_at_the_first_release_and_again_only_after_all_keys_are_released():
    matcher = default_shortcuts()
    assert fired("+Left Ctrl", "+Left Windows", matcher=matcher) == []
    assert fired("-Left Windows", matcher=matcher) == ["dictate"]
    assert fired("+Left Windows", "-Left Windows", "-Left Ctrl", matcher=matcher) == []
    assert fired("+Left Ctrl", "+Left Windows", "-Left Windows", "-Left Ctrl", matcher=matcher) == ["dictate"]


def test_a_custom_shortcut_with_an_ordinary_key_runs_when_that_key_goes_down():
    matcher = ShortcutMatcher({"dictate": ("Left Ctrl", "Space"), "write": ("Shift", "F5")})
    assert fired("+Left Ctrl", matcher=matcher) == []
    assert fired("+Space", matcher=matcher) == ["dictate"]
    assert fired("+Space", "-Space", "+Space", "-Space", "-Left Ctrl", matcher=matcher) == []
    assert fired("+Left Ctrl", "+Left Shift", "+Space", "-Space", "-Left Shift", "-Left Ctrl", matcher=matcher) == []
    assert fired("+Right Shift", "+F5", "-F5", "-Right Shift", matcher=matcher) == ["write"]


# Which app the user is in

@pytest.mark.parametrize("process, title, name", [
    ("WindowsTerminal.exe", "Claude Code", "Claude Code"),
    ("powershell.exe", "fixing tests - CLAUDE", "Claude Code"),
    ("WindowsTerminal.exe", "PowerShell", "Terminal"),
    ("WINWORD.EXE", "Letter - Word", "Word"),
    ("winword.exe", "Letter - Word", "Word"),
    ("Code.exe", "main.py", "VS Code"),
    ("chrome.exe", "Claude", "Browser"),
    ("msedge.exe", "News", "Browser"),
    ("firefox.exe", "News", "Browser"),
    ("brave.exe", "News", "Browser"),
    ("notepad.exe", "Untitled", "notepad"),
])
def test_apps_are_shown_by_the_names_people_know(process, title, name):
    assert app_name(process, title) == name


@pytest.mark.parametrize("process, expected", [
    *[(name, True) for name in TERMINALS],
    ("WINDOWSTERMINAL.EXE", True),
    ("Code.exe", False),
    ("WINWORD.EXE", False),
    ("chrome.exe", False),
])
def test_terminals_are_recognised(process, expected):
    assert is_terminal(process) is expected


# Fakes: a pretend desktop, clipboard, microphone, speech model, store and writing model

class FakeDesktop:
    def __init__(self, clipboard, front):
        self.clipboard, self.front = clipboard, front
        self.closed = False         # True = the original window cannot be brought back
        self.pasted = []            # (window in front, text on the clipboard) at each Ctrl + V
        self.keys = []              # every key press, in order

    def foreground(self):
        return self.front

    def activate(self, target):
        if not self.closed:
            self.front = target
        return not self.closed

    def press_paste(self):
        self.keys.append("paste")
        self.pasted.append((self.front, self.clipboard.content))

    def press_enter(self):
        self.keys.append("enter")

    def selection(self, target):
        return None


class FakeClipboard:
    def __init__(self, content="copied earlier"):
        self.content = content      # text, or any other object for a picture

    def snapshot(self):
        return {"saved": self.content}

    def restore(self, snapshot):
        self.content = snapshot["saved"]

    def write_text(self, text):
        self.content = text

    def read_text(self):
        return self.content if isinstance(self.content, str) else None


class FakeRecorder:
    def __init__(self):
        self.running, self.error = False, None

    def start(self, on_audio, on_level):
        if self.error:
            raise self.error
        self.running = True
        on_audio(np.zeros(1600, dtype=np.float32))

    def stop(self):
        self.running = False


class FakeLive:
    """Returns the transcript only if the microphone's audio reached it."""

    def __init__(self, transcript):
        self.transcript, self.heard = transcript, False

    def start(self):
        self.heard = False

    def feed(self, audio):
        self.heard = True

    def finish(self):
        return self.transcript if self.heard else ""

    def cancel(self):
        self.heard = False


class FakeStore:
    def __init__(self, settings):
        self.current, self.entries = settings, []

    def settings(self):
        return self.current

    def update_settings(self, **changes):
        self.current = replace(self.current, **changes)
        return self.current

    def add_entry(self, mode, app, text, seconds):
        self.entries.append((mode, app, text, seconds))

    def words(self):
        return []

    def snippets(self):
        return []


class FakeWriter:
    def __init__(self):
        self.asked, self.error, self.while_thinking = [], None, lambda: None

    def answer(self, *question):
        self.asked.append(question)
        self.while_thinking()
        if self.error:
            raise self.error
        return "Text from the writing model."

    def prompt(self, text, files):
        return self.answer(text, files)

    def write(self, request):
        return self.answer(request)

    def edit(self, selected, instruction):
        return self.answer(selected, instruction)


class App:
    """The real controller, joined to the fakes above."""

    def __init__(self, transcript="Open the settings page.", window=WORD, run=lambda job: job(), **settings):
        self.recorder, self.live = FakeRecorder(), FakeLive(transcript)
        self.clipboard = FakeClipboard()
        self.desktop = FakeDesktop(self.clipboard, window)
        self.store, self.writer = FakeStore(Settings(**settings)), FakeWriter()
        self.states, self.now = [], 100.0
        self.controller = Controller(
            recorder=self.recorder, live=self.live, desktop=self.desktop, clipboard=self.clipboard, store=self.store,
            writer=self.writer, on_state=self.states.append, run=run, clock=lambda: self.now, wait=lambda seconds: None)

    def press(self, action="dictate"):
        self.controller.handle(action)

    @property
    def phase(self):
        return self.controller.state.phase

    def assert_nothing_happened(self):
        assert self.desktop.keys == []
        assert self.clipboard.content == "copied earlier"
        assert self.store.entries == []


# Pasting

@pytest.mark.parametrize("before", ["copied earlier", object()], ids=["text", "a picture"])
def test_paste_goes_to_the_original_window_and_puts_the_clipboard_back(before):
    clipboard = FakeClipboard(before)
    desktop = FakeDesktop(clipboard, front=TERMINAL)
    assert paste("Hello there.", WORD, desktop, clipboard, wait=lambda seconds: None) == PasteResult.PASTED
    assert desktop.pasted == [(WORD, "Hello there.")]
    assert desktop.keys == ["paste"]
    assert clipboard.content is before


def test_something_the_user_copies_during_the_paste_is_kept():
    clipboard = FakeClipboard()
    desktop = FakeDesktop(clipboard, front=WORD)

    def user_copies_after_the_paste(seconds):
        if desktop.pasted:
            clipboard.content = "copied just now"

    paste("Hello there.", WORD, desktop, clipboard, wait=user_copies_after_the_paste)
    assert clipboard.content == "copied just now"


def test_if_the_window_is_gone_the_text_stays_copied_and_no_key_is_pressed():
    clipboard = FakeClipboard()
    desktop = FakeDesktop(clipboard, front=TERMINAL)
    desktop.closed = True
    result = paste("Hello there.", WORD, desktop, clipboard, press_enter=True, wait=lambda seconds: None)
    assert result == PasteResult.COPIED
    assert clipboard.content == "Hello there."
    assert desktop.keys == []


@pytest.mark.parametrize("text, pasted", [
    ("git status\n", "git status"),
    ("git status\r\n\r\n", "git status"),
    ("first line\nsecond line\n", "first line\nsecond line"),
])
def test_a_terminal_never_gets_a_line_break_at_the_end(text, pasted):
    clipboard = FakeClipboard()
    desktop = FakeDesktop(clipboard, front=TERMINAL)
    paste(text, TERMINAL, desktop, clipboard, wait=lambda seconds: None)
    assert desktop.pasted == [(TERMINAL, pasted)]
    assert clipboard.content == "copied earlier"


@pytest.mark.parametrize("setting, keys", [(False, ["paste"]), (True, ["paste", "enter"])])
def test_enter_is_pressed_only_when_the_setting_is_on(setting, keys):
    app = App(window=TERMINAL, press_enter=setting)
    app.press()
    app.press()
    assert app.desktop.keys == keys


# From the shortcut to the pasted text

@pytest.mark.parametrize("second_press", ["dictate", "write"])
def test_dictation_pastes_into_the_window_where_recording_started(second_press):
    app = App(window=TERMINAL)
    app.press("dictate")
    assert app.recorder.running
    assert (app.phase, app.controller.state.mode) == (Phase.RECORDING, Mode.DICTATE)
    app.desktop.front = WORD                    # the user switches windows while talking
    app.press(second_press)                     # either shortcut stops the recording
    assert not app.recorder.running
    assert app.desktop.pasted == [(TERMINAL, "Open the settings page.")]
    assert app.writer.asked == []
    assert [state.phase for state in app.states] == [Phase.RECORDING, Phase.WORKING, Phase.IDLE]


@pytest.mark.parametrize("exact_words, pasted", [(False, "Fix the login page."), (True, "Um, fix the login page.")])
def test_ums_are_removed_unless_exact_words_is_on(exact_words, pasted):
    app = App("Um, fix the login page.", exact_words=exact_words)
    app.press()
    app.press()
    assert app.desktop.pasted == [(WORD, pasted)]


def test_prompt_mode_pastes_the_models_prompt(tmp_path):
    (tmp_path / "login_form.py").touch()
    app = App("Um, fix the login page.", prompt_mode=True, project_folder=str(tmp_path))
    app.press()
    assert app.controller.state.mode == Mode.PROMPT
    app.press()
    assert app.writer.asked == [("Fix the login page.", ["login_form.py"])]
    assert app.desktop.pasted == [(WORD, "Text from the writing model.")]


def test_prompt_mode_pastes_the_plain_text_when_the_model_fails():
    app = App("Um, fix the login page.", prompt_mode=True)
    app.writer.error = ModelError("The writing model did not answer. Try again.")
    app.press()
    app.press()
    assert app.desktop.pasted == [(WORD, "Fix the login page.")]
    assert app.phase == Phase.IDLE


def test_write_mode_pastes_what_the_model_wrote():
    app = App("Write a short thank you note.")
    app.press("write")
    assert app.controller.state.mode == Mode.WRITE
    app.press("write")
    assert app.writer.asked == [("Write a short thank you note.",)]
    assert app.desktop.pasted == [(WORD, "Text from the writing model.")]


def test_when_writing_fails_nothing_is_pasted_and_the_reason_is_shown():
    app = App("Write a short thank you note.")
    app.writer.error = ModelError("The writing model did not answer. Try again.")
    app.press("write")
    app.press("write")
    app.assert_nothing_happened()
    assert app.phase == Phase.FAILED
    assert app.controller.state.message == "The writing model did not answer. Try again."


def test_if_the_window_was_closed_the_dictation_is_copied_and_saved():
    app = App(press_enter=True)
    app.press()
    app.desktop.closed = True
    app.press()
    assert app.phase == Phase.COPIED
    assert app.clipboard.content == "Open the settings page."
    assert app.desktop.keys == []
    assert [entry[2] for entry in app.store.entries] == ["Open the settings page."]


@pytest.mark.parametrize("action, settings, mode, text, used", [
    ("dictate", {}, Mode.DICTATE, "Open the settings page.", (True, False)),
    ("dictate", {"prompt_mode": True}, Mode.PROMPT, "Text from the writing model.", (True, False)),
    ("write", {}, Mode.WRITE, "Text from the writing model.", (False, True)),
])
def test_history_gets_the_final_text_and_the_shortcut_counts_as_used(action, settings, mode, text, used):
    jobs = []
    app = App(run=jobs.append, **settings)
    app.press(action)
    app.now += 4.5                              # the user talks for 4.5 seconds
    app.press(action)
    app.now += 2                                # the work afterwards is not talking time
    jobs[0]()
    assert app.store.entries == [(mode, "Word", text, 4.5)]
    assert (app.store.current.used_dictate, app.store.current.used_write) == used


# Cancelling, and things that go wrong

def test_cancel_while_recording_pastes_and_saves_nothing():
    app = App()
    app.press()
    app.controller.cancel()
    assert not app.recorder.running
    assert app.phase == Phase.IDLE
    app.assert_nothing_happened()


def test_cancel_while_working_pastes_and_saves_nothing_even_if_a_new_recording_has_started():
    jobs = []
    app = App(run=jobs.append)
    app.press()
    app.press()
    assert app.phase == Phase.WORKING
    app.controller.cancel()
    assert app.phase == Phase.IDLE
    app.press()                                 # a new recording starts before the old work ends
    jobs[0]()
    app.assert_nothing_happened()
    assert app.phase == Phase.RECORDING


def test_cancel_while_the_model_is_thinking_throws_its_answer_away():
    app = App()
    app.writer.while_thinking = app.controller.cancel
    app.press("write")
    app.press("write")
    assert app.writer.asked
    app.assert_nothing_happened()
    assert app.phase == Phase.IDLE


def test_presses_while_working_are_ignored():
    jobs = []
    app = App(run=jobs.append)
    app.press()
    app.press()
    app.press("dictate")
    app.press("write")
    assert app.phase == Phase.WORKING
    assert not app.recorder.running
    assert len(jobs) == 1
    jobs[0]()
    assert app.desktop.pasted == [(WORD, "Open the settings page.")]


@pytest.mark.parametrize("action", ["dictate", "write"])
def test_a_recording_without_words_pastes_nothing(action):
    app = App(transcript="")
    app.press(action)
    app.press(action)
    assert app.phase == Phase.IDLE
    app.assert_nothing_happened()


def test_a_missing_microphone_is_explained_and_dictation_works_once_it_is_back():
    app = App()
    app.recorder.error = VoxaError("No microphone was found. Plug one in and try again.")
    app.press()
    assert app.phase == Phase.FAILED
    assert app.controller.state.message == "No microphone was found. Plug one in and try again."
    app.assert_nothing_happened()
    app.recorder.error = None
    app.press()
    app.press()
    assert app.desktop.pasted == [(WORD, "Open the settings page.")]


@pytest.mark.parametrize("part, method", [
    ("recorder", "start"), ("live", "finish"), ("clipboard", "write_text"), ("store", "add_entry"),
])
def test_an_unexpected_error_never_crashes_and_the_next_dictation_works(monkeypatch, part, method):
    app = App()

    def breaks(*args, **kwargs):
        raise RuntimeError("internal detail 0x80004005")

    with monkeypatch.context() as patch:
        patch.setattr(getattr(app, part), method, breaks)
        app.press()
        if app.phase == Phase.RECORDING:
            app.press()
    assert app.phase == Phase.FAILED
    assert app.controller.state.message
    assert "0x80004005" not in app.controller.state.message
    app.desktop.pasted.clear()
    app.press()
    app.press()
    assert app.desktop.pasted == [(WORD, "Open the settings page.")]
    assert app.phase == Phase.IDLE
