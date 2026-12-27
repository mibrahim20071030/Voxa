"""Turns a key press in a window into the names the contract uses, telling the left and right keys apart."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

MODIFIERS = ("Left Ctrl", "Right Ctrl", "Windows", "Shift", "Alt", "Right Alt")  # also the order they are shown in
EXTENDED = 0x100  # Windows sets this for the right Ctrl and Alt

# Windows virtual key codes. Shift and Windows have one name for both sides; Alt means the left one only.
SIDED = {0x10: ("Shift", "Shift"), 0x11: ("Left Ctrl", "Right Ctrl"), 0x12: ("Alt", "Right Alt")}
CODES = {
    0xA0: "Shift", 0xA1: "Shift", 0xA2: "Left Ctrl", 0xA3: "Right Ctrl", 0xA4: "Alt", 0xA5: "Right Alt",
    0x5B: "Windows", 0x5C: "Windows",
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space",
    0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
    **{ord(character): character for character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    0x5D: "Menu", 0x90: "Num Lock", 0x91: "Scroll Lock",
    0x6A: "Numpad *", 0x6B: "Numpad +", 0x6D: "Numpad -", 0x6E: "Numpad .", 0x6F: "Numpad /",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
    **{0x60 + digit: f"Numpad {digit}" for digit in range(10)},
    **{0x6F + number: f"F{number}" for number in range(1, 25)},
}
# With Num Lock off, the number pad sends these without the extended flag.
NUMPAD = {0x0C: "5", 0x21: "9", 0x22: "3", 0x23: "1", 0x24: "7", 0x25: "4", 0x26: "8", 0x27: "6", 0x28: "2", 0x2D: "0", 0x2E: "."}
# For key presses without a Windows code, such as those a test makes.
QT_KEYS = {
    Qt.Key.Key_Control: "Left Ctrl", Qt.Key.Key_Shift: "Shift", Qt.Key.Key_Alt: "Alt", Qt.Key.Key_AltGr: "Right Alt",
    Qt.Key.Key_Meta: "Windows", Qt.Key.Key_Super_L: "Windows", Qt.Key.Key_Super_R: "Windows",
    Qt.Key.Key_Backspace: "Backspace", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "Tab", Qt.Key.Key_Return: "Enter",
    Qt.Key.Key_Enter: "Enter", Qt.Key.Key_Pause: "Pause", Qt.Key.Key_CapsLock: "Caps Lock", Qt.Key.Key_Escape: "Esc",
    Qt.Key.Key_Space: "Space", Qt.Key.Key_PageUp: "Page Up", Qt.Key.Key_PageDown: "Page Down", Qt.Key.Key_End: "End",
    Qt.Key.Key_Home: "Home", Qt.Key.Key_Left: "Left", Qt.Key.Key_Up: "Up", Qt.Key.Key_Right: "Right",
    Qt.Key.Key_Down: "Down", Qt.Key.Key_Print: "Print Screen", Qt.Key.Key_Insert: "Insert", Qt.Key.Key_Delete: "Delete",
}


def key_name(event: QKeyEvent) -> str:
    """The key's name, or "" for a key Voxa has no name for."""
    return name_from_codes(event.nativeVirtualKey(), event.nativeScanCode()) or _name_from_qt(event.key())


def name_from_codes(virtual_key: int, scan_code: int) -> str:
    if virtual_key in SIDED:
        left, right = SIDED[virtual_key]
        return right if scan_code & EXTENDED else left
    if virtual_key == 0x0D and scan_code & EXTENDED:
        return "Numpad Enter"
    if virtual_key in NUMPAD and scan_code and not scan_code & EXTENDED:
        return f"Numpad {NUMPAD[virtual_key]}"
    return CODES.get(virtual_key, "")


def in_order(keys: list[str]) -> tuple[str, ...]:
    """Modifiers first and always in the same order, however the keys were pressed."""
    return tuple(sorted(keys, key=lambda key: MODIFIERS.index(key) if key in MODIFIERS else len(MODIFIERS)))


def _name_from_qt(key: int) -> str:
    if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        return f"F{key - Qt.Key.Key_F1 + 1}"
    if Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        return chr(key)
    return QT_KEYS.get(key, "")
