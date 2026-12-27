"""What happens to the clipboard when a paste goes wrong half-way."""
import pytest

from voxa.paste import PasteResult, paste
from voxa.types import Target, VoxaError

WORD = Target(hwnd=1, process="WINWORD.EXE", app="Word", is_terminal=False)
TERMINAL = Target(hwnd=2, process="cmd.exe", app="Terminal", is_terminal=True)


class Computer:
    """Plays the desktop and the clipboard. `fail` maps a method's name to the error it raises."""

    def __init__(self, **fail):
        self.fail, self.content, self.front, self.keys = fail, "copied earlier", None, []

    def step(self, name):
        if name in self.fail:
            raise self.fail[name]

    def activate(self, target):
        self.front = target
        return True

    def foreground(self):
        return self.front

    def press_paste(self):
        self.step("press_paste")
        self.keys.append(("paste", self.content))

    def press_enter(self):
        self.step("press_enter")
        self.keys.append("enter")

    def snapshot(self):
        self.step("snapshot")
        return self.content

    def restore(self, snapshot):
        self.step("restore")
        self.content = snapshot

    def write_text(self, text):
        self.content = None  # Windows empties the clipboard before it takes something new
        self.step("write_text")
        self.content = text

    def read_text(self):
        return self.content


def run(computer, text="Hello.", target=WORD, wait=lambda seconds: None, **options):
    return paste(text, target, computer, computer, wait=wait, **options)


def test_when_windows_refuses_the_keys_the_text_stays_copied():
    computer = Computer(press_paste=OSError())
    assert run(computer, press_enter=True) == PasteResult.COPIED
    assert (computer.content, computer.keys) == ("Hello.", [])


@pytest.mark.parametrize("step", ["write_text", "press_paste"])
def test_any_other_error_puts_the_clipboard_back(step):
    computer = Computer(**{step: RuntimeError()})
    with pytest.raises(RuntimeError):
        run(computer)
    assert computer.content == "copied earlier"


def test_a_clipboard_that_cannot_be_put_back_does_not_undo_the_paste():
    computer = Computer(restore=VoxaError("Another app is using the clipboard."))
    assert run(computer) == PasteResult.PASTED


def test_enter_is_not_pressed_in_a_window_the_user_switched_to():
    computer = Computer()

    def user_switches(seconds):
        computer.front = TERMINAL

    assert run(computer, wait=user_switches, press_enter=True) == PasteResult.PASTED
    assert computer.keys == [("paste", "Hello.")]


@pytest.mark.parametrize("target, pasted", [(TERMINAL, "git status"), (WORD, "git status\n  \n")])
def test_spaces_after_the_last_line_break_do_not_hide_it_from_the_terminal_rule(target, pasted):
    computer = Computer()
    run(computer, "git status\n  \n", target)
    assert computer.keys == [("paste", pasted)]


def test_a_clipboard_that_cannot_be_saved_does_not_stop_the_paste():
    computer = Computer(snapshot=VoxaError("busy"))
    assert run(computer) == PasteResult.PASTED
    assert computer.keys == [("paste", "Hello.")]


def test_a_refused_enter_is_still_a_good_paste():
    computer = Computer(press_enter=OSError())
    assert run(computer, press_enter=True) == PasteResult.PASTED
    assert computer.content == "copied earlier"


def test_nothing_is_pasted_in_a_window_the_user_switched_to_during_the_snapshot():
    computer = Computer()
    copied = computer.content

    def slow_snapshot():
        computer.front = TERMINAL
        return copied

    computer.snapshot = slow_snapshot
    assert run(computer) == PasteResult.COPIED
    assert (computer.content, computer.keys) == ("Hello.", [])


def test_no_line_break_reaches_a_terminal_the_user_moved_to_in_the_same_window():
    computer = Computer()
    editor = Target(3, "Code.exe", "VS Code", is_terminal=False)
    computer.foreground = lambda: Target(3, "Code.exe", "VS Code", is_terminal=True)
    assert run(computer, "del notes\n", editor) == PasteResult.PASTED
    assert computer.keys == [("paste", "del notes")]
