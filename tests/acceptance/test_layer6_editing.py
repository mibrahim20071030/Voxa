"""Layer 6, voice editing: highlight text, say the change, and the highlighted text is replaced."""
import numpy as np
import pytest

from voxa.controller import Controller
from voxa.selection import read_selection
from voxa.types import Mode, ModelError, Phase, Settings, Target

WORD = Target(hwnd=1, process="WINWORD.EXE", app="Word", is_terminal=False)
VS_CODE = Target(hwnd=2, process="Code.exe", app="VS Code", is_terminal=False)
BROWSER = Target(hwnd=3, process="chrome.exe", app="Browser", is_terminal=False)
OTHER = Target(hwnd=4, process="notepad.exe", app="notepad", is_terminal=False)
TERMINALS = ["WindowsTerminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "OpenConsole.exe",
             "wezterm-gui.exe", "alacritty.exe"]


# Finding the highlighted text. `copy` stands for pressing Ctrl + C, which stops a running program in a terminal.

def must_not_copy():
    pytest.fail("Ctrl + C was pressed")


def is_blank(text):
    return text is None or not text.strip()


@pytest.mark.parametrize("target", [WORD, VS_CODE, BROWSER], ids=lambda target: target.app)
def test_when_the_app_says_what_is_highlighted_nothing_is_copied(target):
    assert read_selection(target, lambda: "the old words", must_not_copy) == "the old words"


@pytest.mark.parametrize("copied", ["the old words", None])
def test_vs_code_is_asked_with_a_copy_when_it_does_not_answer(copied):
    assert read_selection(VS_CODE, lambda: None, lambda: copied) == copied


@pytest.mark.parametrize("answer", [None, "", "  \n"])
@pytest.mark.parametrize("target", [WORD, BROWSER, OTHER], ids=lambda target: target.app)
def test_other_apps_are_never_copied_from(target, answer):
    assert is_blank(read_selection(target, lambda: answer, must_not_copy))


@pytest.mark.parametrize("answer", [None, "", "  \n", "the old words"])
# Code.exe here is the terminal inside VS Code, which the desktop marks with is_terminal=True.
@pytest.mark.parametrize("process", [*TERMINALS, "WINDOWSTERMINAL.EXE", "Code.exe"])
def test_a_terminal_is_never_sent_ctrl_c(process, answer):
    terminal = Target(hwnd=5, process=process, app="Terminal", is_terminal=True)
    read_selection(terminal, lambda: answer, must_not_copy)


# Editing by voice, with a pretend app that has some text highlighted

class FakeApp:
    """Plays the window, the clipboard, the microphone, the speech model, the store and the writing model."""

    def __init__(self, highlighted, said="Make it shorter."):
        self.highlighted, self.said = highlighted, said
        self.front, self.clipboard = WORD, "copied earlier"
        self.pasted, self.asked, self.entries = [], [], []
        self.error = None
        self.current = Settings()
        self.jobs = []
        self.controller = Controller(
            recorder=self.Recorder(), live=self.Live(self), desktop=self, clipboard=self, store=self, writer=self,
            on_state=lambda state: None, run=self.jobs.append, clock=lambda: 0.0, wait=lambda seconds: None)

    class Recorder:
        def start(self, on_audio, on_level):
            on_audio(np.zeros(1600, dtype=np.float32))

        def stop(self):
            pass

    class Live:
        def __init__(self, app):
            self.app = app

        def start(self):
            pass

        def feed(self, audio):
            pass

        def finish(self):
            return self.app.said

        def cancel(self):
            pass

    # The window
    def foreground(self):
        return self.front

    def activate(self, target):
        self.front = target
        return True

    def selection(self, target):
        return self.highlighted

    def press_paste(self):
        self.pasted.append((self.front, self.clipboard))

    def press_enter(self):
        pytest.fail("Enter was pressed")

    # The clipboard
    def snapshot(self):
        return self.clipboard

    def restore(self, snapshot):
        self.clipboard = snapshot

    def write_text(self, text):
        self.clipboard = text

    def read_text(self):
        return self.clipboard

    # The store
    def settings(self):
        return self.current

    def update_settings(self, **changes):
        return self.current

    def add_entry(self, mode, app, text, seconds):
        self.entries.append((mode, app, text))

    def words(self):
        return []

    def snippets(self):
        return []

    # The writing model
    def answer(self, *question):
        self.asked.append(question)
        if self.error:
            raise self.error
        return "New words."

    def prompt(self, text, files):
        return self.answer("prompt", text)

    def write(self, request):
        return self.answer("write", request)

    def edit(self, selected, instruction):
        return self.answer("edit", selected, instruction)

    # What the user does
    def speak(self, action):
        self.controller.handle(action)
        mode = self.controller.state.mode
        self.controller.handle(action)
        return mode

    def finish_work(self):
        self.jobs.pop()()


def test_with_text_highlighted_the_write_shortcut_replaces_it():
    app = FakeApp(highlighted="These are the old words.")
    assert app.speak("write") == Mode.EDIT
    app.finish_work()
    assert app.asked == [("edit", "These are the old words.", "Make it shorter.")]
    assert app.pasted == [(WORD, "New words.")]
    assert app.clipboard == "copied earlier"
    assert app.entries == [(Mode.EDIT, "Word", "New words.")]
    assert app.controller.state.phase == Phase.IDLE


@pytest.mark.parametrize("highlighted", [None, "", "   \n"])
def test_with_nothing_highlighted_the_write_shortcut_writes_new_text(highlighted):
    app = FakeApp(highlighted, said="Write a short thank you note.")
    assert app.speak("write") == Mode.WRITE
    app.finish_work()
    assert app.asked == [("write", "Write a short thank you note.")]
    assert app.pasted == [(WORD, "New words.")]


def test_with_text_highlighted_the_dictate_shortcut_still_dictates():
    app = FakeApp(highlighted="These are the old words.")
    assert app.speak("dictate") == Mode.DICTATE
    app.finish_work()
    assert app.asked == []
    assert app.pasted == [(WORD, "Make it shorter.")]


def test_when_the_model_fails_the_highlighted_text_is_left_alone():
    app = FakeApp(highlighted="These are the old words.")
    app.error = ModelError("The writing model did not answer. Try again.")
    app.speak("write")
    app.finish_work()
    assert (app.pasted, app.entries, app.clipboard) == ([], [], "copied earlier")
    assert app.controller.state.phase == Phase.FAILED
    assert app.controller.state.message == "The writing model did not answer. Try again."


def test_cancelling_an_edit_leaves_the_highlighted_text_alone():
    app = FakeApp(highlighted="These are the old words.")
    app.speak("write")
    app.controller.cancel()
    app.finish_work()
    assert (app.pasted, app.entries, app.clipboard) == ([], [], "copied earlier")
    assert app.controller.state.phase == Phase.IDLE
