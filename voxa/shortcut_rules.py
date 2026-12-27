"""Which keys the user may choose as a shortcut, and why the others are refused."""
import sys
from collections.abc import Callable
from itertools import product

MODIFIERS = ("Ctrl", "Shift", "Alt", "Windows")
# The physical keys a name in a shortcut stands for. `Alt` is only the left one, because AltGr is the right one.
SIDES = {
    "Shift": ("Left Shift", "Right Shift"),
    "Windows": ("Left Windows", "Right Windows"),
    "Ctrl": ("Left Ctrl", "Right Ctrl"),
    "Alt": ("Left Alt",),
}
OTHER_NAMES = {"Escape": "Esc", "Del": "Delete"}
KNOWN = {
    frozenset(keys.split(" + ")): use
    for keys, use in {
        "Ctrl + C": "copy",
        "Ctrl + V": "paste",
        "Ctrl + X": "cut",
        "Ctrl + Z": "undo",
        "Ctrl + Y": "redo",
        "Ctrl + A": "select everything",
        "Ctrl + S": "save",
        "Ctrl + F": "find",
        "Ctrl + P": "print",
        "Ctrl + N": "open a new window or file",
        "Ctrl + O": "open a file",
        "Ctrl + W": "close a tab or window",
        "Ctrl + T": "open a new tab",
        "Alt + Tab": "switch windows",
        "Alt + F4": "close the window",
        "Windows + L": "lock the computer",
        "Windows + D": "show the desktop",
        "Windows + E": "open File Explorer",
        "Windows + R": "open Run",
        "Windows + V": "open the clipboard history",
        "Windows + Tab": "switch windows",
        "Windows + I": "open Windows Settings",
        "Windows + S": "search Windows",
        "Ctrl + Shift + Esc": "open Task Manager",
        "Ctrl + Alt + Delete": "open the Windows security screen",
    }.items()
}

# For RegisterHotKey
MODIFIER_FLAGS = {"Alt": 0x1, "Ctrl": 0x2, "Shift": 0x4, "Windows": 0x8}
NO_REPEAT = 0x4000
KEY_CODES = {
    "Backspace": 0x08, "Tab": 0x09, "Enter": 0x0D, "Pause": 0x13, "Caps Lock": 0x14, "Esc": 0x1B, "Space": 0x20,
    "Page Up": 0x21, "Page Down": 0x22, "End": 0x23, "Home": 0x24, "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
    "Print Screen": 0x2C, "Insert": 0x2D, "Delete": 0x2E,
    **{character: ord(character) for character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    **{f"F{number}": 0x6F + number for number in range(1, 25)},
}
ALREADY_REGISTERED = 1409  # Windows error code
HOTKEY_ID = 0x7658  # any number below 0xC000


def claimed_by_another_app(keys: tuple[str, ...]) -> bool:
    """Ask Windows, by claiming the keys and letting go at once. False when Windows cannot tell."""
    hotkey = _hotkey(keys)
    if hotkey is None or sys.platform != "win32":
        return False
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if user32.RegisterHotKey(None, HOTKEY_ID, *hotkey):
        user32.UnregisterHotKey(None, HOTKEY_ID)
        return False
    return ctypes.get_last_error() == ALREADY_REGISTERED


def problem_with(
    keys: tuple[str, ...], other: tuple[str, ...], claimed: Callable[[tuple[str, ...]], bool] = claimed_by_another_app
) -> str:
    """Why these keys cannot be a shortcut, as one sentence for the user, or "" when they can."""
    shown = " + ".join(keys)
    if len(set(keys)) < 2:
        return f"{shown or 'This'} is not enough for a shortcut, so press at least two keys together."
    general = frozenset(_general(key) for key in keys)
    if not general.intersection(MODIFIERS):
        return f"{shown} would go off while you type, so include Ctrl, Shift, Alt or Windows."
    if general in KNOWN:
        return f"{shown} is already used to {KNOWN[general]}, so choose other keys."
    if _clash(keys, other):
        return f"{shown} would get mixed up with Voxa's other shortcut, {' + '.join(other)}, so choose other keys."
    if claimed(keys):
        return f"{shown} is already used by Windows or another app, so choose other keys."
    return ""


def _general(key: str) -> str:
    """The key without its side: "Left Ctrl" becomes "Ctrl", but the arrow key "Left" stays."""
    name = key.removeprefix("Left ").removeprefix("Right ")
    return OTHER_NAMES.get(name, name)


def _clash(keys: tuple[str, ...], other: tuple[str, ...]) -> bool:
    """Whether some way of pressing one shortcut could also set off the other."""
    return any(_same_press(mine, theirs) for mine in _presses(keys) for theirs in _presses(other))


def _same_press(mine: frozenset[str], theirs: frozenset[str]) -> bool:
    if mine == theirs:
        return True
    # With an ordinary key in either one, that key tells the two apart.
    only_modifiers = all(_general(key) in MODIFIERS for key in mine | theirs)
    return only_modifiers and (mine < theirs or theirs < mine)


def _presses(keys: tuple[str, ...]) -> set[frozenset[str]]:
    """Every set of physical keys that sets off this shortcut."""
    return {frozenset(press) for press in product(*(SIDES.get(key, (key,)) for key in keys))}


def _hotkey(keys: tuple[str, ...]) -> tuple[int, int] | None:
    """The flags and key code RegisterHotKey needs. It takes exactly one ordinary key, so None for anything else."""
    general = {_general(key) for key in keys}
    ordinary = [key for key in general if key not in MODIFIERS]
    if len(ordinary) != 1 or ordinary[0] not in KEY_CODES:
        return None
    return sum(MODIFIER_FLAGS[key] for key in general if key in MODIFIERS) | NO_REPEAT, KEY_CODES[ordinary[0]]
