"""The global shortcuts: which key combination runs what, and the Windows hook that watches the keyboard."""
import ctypes
import logging
import queue
import threading
from collections.abc import Callable
from ctypes import wintypes

from voxa.desktop import MASK_KEY, key_is_down, send_keys, user32
from voxa.types import VoxaError

log = logging.getLogger(__name__)

MODIFIERS = {"Left Ctrl", "Right Ctrl", "Left Shift", "Right Shift", "Left Alt", "Right Alt",
             "Left Windows", "Right Windows"}
# What a name in a shortcut stands for. AltGr arrives as Left Ctrl + Right Alt, so "Alt" is only the left one.
EITHER_SIDE = {"Shift": {"Left Shift", "Right Shift"}, "Windows": {"Left Windows", "Right Windows"}, "Alt": {"Left Alt"}}


def _is_modifier(name: str) -> bool:
    return name in MODIFIERS or name in EITHER_SIDE


def _same_keys(shortcut: tuple[str, ...], held: set[str]) -> bool:
    """True if exactly the shortcut's keys are held, one physical key for each name."""
    if len(shortcut) != len(held):
        return False
    left = set(held)
    for name in sorted(shortcut, key=lambda name: name in EITHER_SIDE):  # exact names first
        match = next(iter(left & EITHER_SIDE.get(name, {name})), None)
        if match is None:
            return False
        left.remove(match)
    return True


class ShortcutMatcher:
    """Decides from key presses alone when a shortcut runs. It never touches Windows."""

    def __init__(self, shortcuts: dict[str, tuple[str, ...]]):
        self._on_release = {action: keys for action, keys in shortcuts.items() if keys and all(map(_is_modifier, keys))}
        self._on_press = {action: keys for action, keys in shortcuts.items() if keys and action not in self._on_release}
        self.reset()

    def reset(self) -> None:
        """Start again with nothing held."""
        self.held: set[str] = set()
        self._pressed: set[str] = set()  # everything that went down since the first key did
        self._fired = False              # stays True until every key is released

    def feed(self, key: str, down: bool) -> str | None:
        return self._down(key) if down else self._up(key)

    def _down(self, key: str) -> str | None:
        if key in self.held:  # Windows repeats a key that is held down
            return None
        if not self.held:
            self._pressed, self._fired = set(), False
        self.held.add(key)
        self._pressed.add(key)
        return None if _is_modifier(key) else self._fire(self._on_press)

    def _up(self, key: str) -> str | None:
        if key not in self.held:
            return None
        action = self._fire(self._on_release) if self._pressed == self.held else None
        self.held.remove(key)
        return action

    def _fire(self, shortcuts: dict[str, tuple[str, ...]]) -> str | None:
        if self._fired:
            return None
        action = next((action for action, keys in shortcuts.items() if _same_keys(keys, self.held)), None)
        self._fired = action is not None
        return action


# Key names

_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space",
    0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete", 0x5B: "Left Windows", 0x5C: "Right Windows", 0x5D: "Menu",
    0x6A: "Numpad *", 0x6B: "Numpad +", 0x6D: "Numpad -", 0x6E: "Numpad .", 0x6F: "Numpad /",
    0x90: "Num Lock", 0x91: "Scroll Lock",
    0xA0: "Left Shift", 0xA1: "Right Shift", 0xA2: "Left Ctrl", 0xA3: "Right Ctrl", 0xA4: "Left Alt", 0xA5: "Right Alt",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
    **{code: chr(code) for code in (*range(0x30, 0x3A), *range(0x41, 0x5B))},
    **{0x60 + digit: f"Numpad {digit}" for digit in range(10)},
    **{0x70 + number: f"F{number + 1}" for number in range(24)},
}
# With Num Lock off (or Shift held), number pad keys arrive as these, without the extended flag.
_NUMPAD = {0x0C: "5", 0x21: "9", 0x22: "3", 0x23: "1", 0x24: "7", 0x25: "4", 0x26: "8", 0x27: "6", 0x28: "2",
           0x2D: "0", 0x2E: "."}
_SIDES = {0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt"}
_RIGHT_SHIFT_SCAN = 0x36


def key_name(vk: int, extended: bool, scan: int = 0) -> str:
    """The physical key's name, from the codes Windows gives the hook."""
    if vk in _SIDES:
        right = scan == _RIGHT_SHIFT_SCAN if vk == 0x10 else extended
        return f"{'Right' if right else 'Left'} {_SIDES[vk]}"
    if vk == 0x0D and extended:
        return "Numpad Enter"
    if vk in _NUMPAD and not extended:
        return f"Numpad {_NUMPAD[vk]}"
    return _NAMES.get(vk, f"Key {vk}")


# The Windows hook

_WH_KEYBOARD_LL = 13
_WM_QUIT, _WM_TIMER = 0x0012, 0x0113
_EXTENDED, _INJECTED, _RELEASED = 0x01, 0x10, 0x80
_RENEW_MS = 30_000


class _KeyEvent(ctypes.Structure):
    _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class KeyboardHook:
    """Watches the whole keyboard on its own thread, and runs the actions on another one.

    Windows waits for the hook at every key press and silently removes a slow one, so the hook only decides and
    puts the work in a queue. It is also renewed regularly, in case Windows removed it while the laptop was busy.
    """

    def __init__(self, matcher: ShortcutMatcher, on_action: Callable[[str], None], on_escape: Callable[[], None]):
        self.matcher = matcher  # may be replaced at any time, when the user changes a shortcut
        self.active = False
        self._on_action, self._on_escape = on_action, on_escape
        self._codes: dict[str, int] = {}  # the Windows code of each key seen, by name
        self._esc_taken = False
        self._taken: set[str] = set()  # ordinary keys that ran a shortcut and are still down
        self._work: queue.SimpleQueue[Callable[[], None] | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def start(self) -> None:
        if self._thread:
            return
        started: queue.SimpleQueue[bool] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._watch, args=(started,), name="voxa-keyboard", daemon=True)
        self._thread.start()
        if not started.get():
            self._thread = None
            raise VoxaError("Voxa could not listen for its shortcuts. Restart Voxa and try again.")
        threading.Thread(target=self._run_work, name="voxa-actions", daemon=True).start()

    def stop(self) -> None:
        if not self._thread:
            return
        user32().PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
        self._thread.join(timeout=2)
        self._thread = None
        self._work.put(None)

    # Deciding. Runs inside the hook, so it must be quick.

    def _on_key(self, name: str, vk: int, down: bool) -> bool:
        """Handle one key. True means the key is taken and no app sees it."""
        self._codes[name] = vk
        self._forget_released(name)
        if name == "Esc" and self._takes_esc(down):
            return True
        action = self.matcher.feed(name, down)
        if action is not None:
            self._work.put(lambda: self._on_action(action))
            send_keys((MASK_KEY, True), (MASK_KEY, False))  # keeps the Start menu and menu bars closed
            if down:  # an ordinary key: the app in front must not see it too, or Ctrl + M would press Enter
                self._taken.add(name)
        taken = name in self._taken  # also while Windows repeats it, and when it is released
        if not down:
            self._taken.discard(name)
        return taken

    def _takes_esc(self, down: bool) -> bool:
        """Esc cancels while Voxa is busy. Ctrl + Shift + Esc and the like still belong to Windows."""
        if not down:
            taken, self._esc_taken = self._esc_taken, False
            return taken
        if self._esc_taken:  # Windows repeats a key that is held down
            return True
        self._esc_taken = self.active and not self.matcher.held
        if self._esc_taken:
            self._work.put(self._on_escape)
        return self._esc_taken

    def _forget_released(self, current: str) -> None:
        """Releases on the lock screen and in administrator prompts are never seen, so ask Windows."""
        others = self.matcher.held - {current} - self._taken  # Windows does not know that a taken key is down
        if any(name in self._codes and not key_is_down(self._codes[name]) for name in others):
            self.matcher.reset()

    # Threads

    def _run_work(self) -> None:
        while job := self._work.get():
            try:
                job()
            except Exception as error:  # noqa: BLE001 - one failed action must not end the shortcuts
                log.error("A shortcut action failed: %s", type(error).__name__)

    def _watch(self, started: queue.SimpleQueue[bool]) -> None:
        api = user32()
        procedure_type = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        def on_event(code: int, message: int, address: int) -> int:
            if code == 0 and self._take_event(_KeyEvent.from_address(address)):
                return 1
            return api.CallNextHookEx(None, code, message, address)

        procedure = procedure_type(on_event)  # this name keeps it alive for as long as Windows may call it
        self._thread_id = ctypes.WinDLL("kernel32").GetCurrentThreadId()
        message = wintypes.MSG()
        api.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # creates the message queue that stop() posts to
        hook = api.SetWindowsHookExW(_WH_KEYBOARD_LL, procedure, None, 0)
        started.put(bool(hook))
        if not hook:
            return
        timer = api.SetTimer(None, 0, _RENEW_MS, None)
        while api.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == _WM_TIMER and (renewed := api.SetWindowsHookExW(_WH_KEYBOARD_LL, procedure, None, 0)):
                api.UnhookWindowsHookEx(hook)
                hook = renewed
        api.KillTimer(None, timer)
        api.UnhookWindowsHookEx(hook)

    def _take_event(self, event: _KeyEvent) -> bool:
        if event.flags & _INJECTED:
            return False
        try:
            name = key_name(event.vk, bool(event.flags & _EXTENDED), event.scan)
            return self._on_key(name, event.vk, not event.flags & _RELEASED)
        except Exception as error:  # noqa: BLE001 - never keep a key from the user because of a mistake here
            log.error("The keyboard hook failed: %s", type(error).__name__)
            return False
