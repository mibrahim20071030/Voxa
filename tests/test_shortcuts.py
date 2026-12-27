"""The keyboard hook's decisions, with pretend Windows calls. No hook is installed and no key is pressed."""
import pytest

from voxa import shortcuts
from voxa.shortcuts import KeyboardHook, ShortcutMatcher, key_name
from voxa.types import Settings

CODES = {"Left Shift": 0xA0, "Left Ctrl": 0xA2, "Left Alt": 0xA4, "Left Windows": 0x5B, "Esc": 0x1B, "D": 0x44, "M": 0x4D}
INJECTED, RELEASED = 0x10, 0x80


class Keyboard:
    """Plays the user's hands and Windows, and feeds the real hook."""

    def __init__(self, monkeypatch):
        self.down, self.sent, self.ran = set(), [], []
        monkeypatch.setattr(shortcuts, "send_keys", lambda *strokes: self.sent.extend(strokes))
        monkeypatch.setattr(shortcuts, "key_is_down", lambda vk: vk in self.down)
        matcher = ShortcutMatcher({"dictate": Settings().dictate_keys, "write": Settings().write_keys})
        self.hook = KeyboardHook(matcher, self.ran.append, lambda: self.ran.append("escape"))

    def key(self, step, flags=0):
        """Returns True when the hook keeps the key from the apps."""
        name, down = step[1:], step[0] == "+"
        event = shortcuts._KeyEvent(CODES[name], 0, flags | (0 if down else RELEASED), 0, 0)
        taken = self.hook._take_event(event)
        (self.down.add if down else self.down.discard)(CODES[name])
        return taken

    def keys(self, *steps):
        taken = [self.key(step) for step in steps]
        while not self.hook._work.empty():
            self.hook._work.get()()
        return taken


@pytest.fixture
def keyboard(monkeypatch):
    return Keyboard(monkeypatch)


def test_a_shortcut_sends_the_unassigned_key_before_the_release_and_takes_nothing(keyboard):
    assert keyboard.keys("+Left Ctrl", "+Left Windows") == [False, False]
    assert keyboard.sent == []
    assert keyboard.keys("-Left Windows", "-Left Ctrl") == [False, False]
    assert keyboard.sent == [(0xE8, True), (0xE8, False)]
    assert keyboard.ran == ["dictate"]


def test_simulated_keys_are_ignored(keyboard):
    for step in ("+Left Ctrl", "+Left Windows", "-Left Windows", "-Left Ctrl"):
        assert not keyboard.key(step, INJECTED)
    assert keyboard.keys() == []
    assert keyboard.ran == []


def test_a_release_that_was_never_seen_does_not_leave_a_key_held(keyboard):
    keyboard.keys("+Left Windows")
    keyboard.down.clear()  # released on the lock screen
    keyboard.keys("+Left Ctrl", "-Left Ctrl")
    assert keyboard.ran == []
    keyboard.keys("+Left Ctrl", "+Left Windows", "-Left Ctrl", "-Left Windows")
    assert keyboard.ran == ["dictate"]


def test_esc_is_taken_only_while_voxa_is_busy(keyboard):
    assert keyboard.keys("+Esc", "-Esc") == [False, False]
    keyboard.hook.active = True
    assert keyboard.keys("+Esc", "+Esc") == [True, True]
    keyboard.hook.active = False  # cancelled, while Esc is still down
    assert keyboard.keys("+Esc", "-Esc", "+Esc", "-Esc") == [True, True, False, False]
    assert keyboard.ran == ["escape"]


def test_ctrl_shift_esc_still_opens_task_manager_while_voxa_is_busy(keyboard):
    keyboard.hook.active = True
    assert not any(keyboard.keys("+Left Ctrl", "+Left Shift", "+Esc", "-Esc", "-Left Shift", "-Left Ctrl"))
    assert keyboard.ran == []


def test_a_mistake_in_the_hook_never_keeps_a_key_from_the_user(keyboard):
    keyboard.hook.matcher = None
    assert keyboard.key("+D") is False


@pytest.mark.parametrize("vk, extended, scan, name", [
    (0xA2, False, 0x1D, "Left Ctrl"), (0xA5, True, 0x38, "Right Alt"), (0x5C, True, 0x5C, "Right Windows"),
    (0x11, True, 0x1D, "Right Ctrl"), (0x12, False, 0x38, "Left Alt"),
    (0x10, False, 0x2A, "Left Shift"), (0x10, True, 0x36, "Right Shift"),
    (0x41, False, 0, "A"), (0x31, False, 0, "1"), (0x74, False, 0, "F5"), (0x20, False, 0, "Space"),
    (0x25, True, 0, "Left"), (0x25, False, 0, "Numpad 4"), (0x64, False, 0, "Numpad 4"),
    (0x0D, True, 0, "Numpad Enter"), (0xFF, False, 0, "Key 255"),
])
def test_keys_get_their_physical_names(vk, extended, scan, name):
    assert key_name(vk, extended, scan) == name


def test_two_physical_keys_cannot_stand_for_one_name():
    matcher = ShortcutMatcher({"dictate": ("Left Shift", "Shift")})
    assert [matcher.feed(key, True) for key in ("Right Shift", "Left Shift")] == [None, None]
    assert matcher.feed("Left Shift", False) == "dictate"
    matcher = ShortcutMatcher({"dictate": ("Left Ctrl", "Shift")})
    for key in ("Left Ctrl", "Left Shift", "Right Shift"):
        matcher.feed(key, True)
    assert matcher.feed("Right Shift", False) is None


def test_the_ordinary_key_of_a_shortcut_never_reaches_the_app(keyboard):
    keyboard.hook.matcher = ShortcutMatcher({"dictate": ("Left Ctrl", "M")})
    assert keyboard.keys("+Left Ctrl", "+M") == [False, True]
    keyboard.down.discard(CODES["M"])  # Windows does not count a key that was taken
    assert keyboard.keys("+M", "+Left Ctrl", "-M", "-Left Ctrl") == [True, False, True, False]
    assert keyboard.ran == ["dictate"]
    assert keyboard.keys("+M", "-M") == [False, False]
