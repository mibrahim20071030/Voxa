"""The other apps on the screen: which window is in front, pressing keys in it, and the clipboard."""
import ctypes
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager, suppress
from ctypes import wintypes
from functools import lru_cache
from pathlib import PureWindowsPath

from voxa.selection import MAX_CHARS, TOO_SLOW, copied_highlight, may_copy, read_selection, too_long
from voxa.types import Target, VoxaError

log = logging.getLogger(__name__)

TERMINALS = {"windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "openconsole.exe",
             "wezterm-gui.exe", "alacritty.exe"}
SHIFT_PASTE_TERMINALS = {"wezterm-gui.exe", "alacritty.exe"}  # these paste with Ctrl + Shift + V
VS_CODE = "code.exe"
APP_NAMES = {"winword.exe": "Word", VS_CODE: "VS Code",
             **dict.fromkeys(("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe"), "Browser")}

KEYS_RELEASED_S = 0.7  # how long to wait for the user to let go of the shortcut
IN_FRONT_S = 0.5       # how long a window may take to come to the front
FOCUS_CHECK_S = 0.25   # how long VS Code may take to say where its focus is
SELECTION_S = 0.3      # how long finding the highlighted text may take
VS_CODE_S = 0.8        # the same for VS Code, where a copy has to wait until the shortcut is released
VS_CODE_ANSWER_S = 0.15  # the part of that for its own answer, so there is time left for a copy
LATE_COPY_S = 2.0      # how long VS Code may take to copy and still get the user's clipboard put back
RESTORE_TRIES = 3
CLIPBOARD_TRIES, CLIPBOARD_PAUSE_S = 20, 0.025
SNAPSHOT_S = 0.5       # an app may be slow to hand over what it copied
REACT_S = 3.0          # how long a busy app may take to react to a paste
COPY_MARGIN_S = 0.1    # so that the answer of the copying thread is not missed by a moment
_ERROR_TIMEOUT = 1460


def app_name(process: str, title: str) -> str:
    """The name shown to the user."""
    if is_terminal(process):
        return "Claude Code" if "claude" in title.lower() else "Terminal"
    without_exe = process[:-4] if process.lower().endswith(".exe") else process
    return APP_NAMES.get(process.lower(), without_exe)


def is_terminal(process: str) -> bool:
    return process.lower() in TERMINALS


# Keys

MASK_KEY = 0xE8  # assigned to nothing, so no app reacts to it
_SHIFT, _CTRL, _ENTER, _C, _V = 0xA0, 0xA2, 0x0D, 0x43, 0x56
_RIGHT_CTRL = 0xA3
_MODIFIERS = (0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C)  # left and right Shift, Ctrl, Alt and Windows
_EXTENDED_KEYS = {0xA3, 0xA5, 0x5B, 0x5C}
_INPUT_KEYBOARD, _KEY_EXTENDED, _KEY_UP = 1, 0x1, 0x2


class _KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t)]


class _MouseInput(ctypes.Structure):  # never sent, but Windows checks the size of the largest kind of input
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _InputUnion(ctypes.Union):
    _fields_ = [("key", _KeyInput), ("mouse", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _InputUnion)]


def _declare(library, functions: dict[str, tuple]) -> None:
    """Set result and argument types. Without them, ctypes cuts 64-bit handles off at 32 bits."""
    for name, (result, *arguments) in functions.items():
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments


@lru_cache(maxsize=1)
def user32():
    library = ctypes.WinDLL("user32", use_last_error=True)
    pointer, text = ctypes.c_void_p, wintypes.LPWSTR
    _declare(library, {
        # Keys
        "SendInput": (wintypes.UINT, wintypes.UINT, pointer, ctypes.c_int),
        "GetAsyncKeyState": (wintypes.SHORT, ctypes.c_int),
        "MapVirtualKeyW": (wintypes.UINT, wintypes.UINT, wintypes.UINT),
        # The keyboard hook
        "SetWindowsHookExW": (wintypes.HHOOK, ctypes.c_int, pointer, wintypes.HINSTANCE, wintypes.DWORD),
        "UnhookWindowsHookEx": (wintypes.BOOL, wintypes.HHOOK),
        "CallNextHookEx": (wintypes.LPARAM, wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM),
        "GetMessageW": (ctypes.c_int, pointer, wintypes.HWND, wintypes.UINT, wintypes.UINT),
        "PeekMessageW": (wintypes.BOOL, pointer, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT),
        "PostThreadMessageW": (wintypes.BOOL, wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
        "SetTimer": (ctypes.c_size_t, wintypes.HWND, ctypes.c_size_t, wintypes.UINT, pointer),
        "KillTimer": (wintypes.BOOL, wintypes.HWND, ctypes.c_size_t),
        # Windows on the screen
        "GetForegroundWindow": (wintypes.HWND,),
        "SetForegroundWindow": (wintypes.BOOL, wintypes.HWND),
        "GetWindowThreadProcessId": (wintypes.DWORD, wintypes.HWND, pointer),
        "InternalGetWindowText": (ctypes.c_int, wintypes.HWND, text, ctypes.c_int),
        "GetClassNameW": (ctypes.c_int, wintypes.HWND, text, ctypes.c_int),
        "IsIconic": (wintypes.BOOL, wintypes.HWND),
        "SendMessageTimeoutW": (wintypes.LPARAM, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                wintypes.UINT, wintypes.UINT, pointer),
        "ShowWindowAsync": (wintypes.BOOL, wintypes.HWND, ctypes.c_int),
        "CreateWindowExW": (wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                            wintypes.HINSTANCE, pointer),
        "DestroyWindow": (wintypes.BOOL, wintypes.HWND),
        # The clipboard
        "OpenClipboard": (wintypes.BOOL, wintypes.HWND),
        "CloseClipboard": (wintypes.BOOL,),
        "EmptyClipboard": (wintypes.BOOL,),
        "EnumClipboardFormats": (wintypes.UINT, wintypes.UINT),
        "GetClipboardFormatNameW": (ctypes.c_int, wintypes.UINT, text, ctypes.c_int),
        "RegisterClipboardFormatW": (wintypes.UINT, wintypes.LPCWSTR),
        "GetClipboardData": (wintypes.HANDLE, wintypes.UINT),
        "SetClipboardData": (wintypes.HANDLE, wintypes.UINT, wintypes.HANDLE),
        "GetClipboardSequenceNumber": (wintypes.DWORD,),
        "GetClipboardOwner": (wintypes.HWND,),
    })
    return library


@lru_cache(maxsize=1)
def _kernel32():
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    _declare(library, {
        "OpenProcess": (wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
        "GetCurrentProcess": (wintypes.HANDLE,),
        "CloseHandle": (wintypes.BOOL, wintypes.HANDLE),
        "QueryFullProcessImageNameW": (wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, pointer),
        "GlobalAlloc": (wintypes.HGLOBAL, wintypes.UINT, ctypes.c_size_t),
        "GlobalFree": (wintypes.HGLOBAL, wintypes.HGLOBAL),
        "GlobalSize": (ctypes.c_size_t, wintypes.HGLOBAL),
        "GlobalLock": (pointer, wintypes.HGLOBAL),
        "GlobalUnlock": (wintypes.BOOL, wintypes.HGLOBAL),
    })
    return library


@lru_cache(maxsize=1)
def _advapi32():
    library = ctypes.WinDLL("advapi32", use_last_error=True)
    _declare(library, {
        "OpenProcessToken": (wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p),
        "GetTokenInformation": (wintypes.BOOL, wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.c_void_p),
    })
    return library


def _last_error() -> OSError:
    return ctypes.WinError(ctypes.get_last_error())


def send_keys(*strokes: tuple[int, bool]) -> None:
    """Press (True) and release (False) keys in one go, so nothing the user types gets in between."""
    inputs = (_Input * len(strokes))()
    for item, (vk, down) in zip(inputs, strokes, strict=True):
        flags = (0 if down else _KEY_UP) | (_KEY_EXTENDED if vk in _EXTENDED_KEYS else 0)
        item.type = _INPUT_KEYBOARD
        item.union.key = _KeyInput(vk, user32().MapVirtualKeyW(vk, 0), flags, 0, 0)
    if user32().SendInput(len(inputs), inputs, ctypes.sizeof(_Input)) != len(inputs):
        raise _last_error()


def key_is_down(vk: int) -> bool:
    return bool(user32().GetAsyncKeyState(vk) & 0x8000)


# Windows on the screen

class Screen:
    """The few questions and commands WindowsDesktop needs from Windows, so tests can replace them."""

    send_keys = staticmethod(send_keys)
    key_is_down = staticmethod(key_is_down)

    def front(self) -> int:
        return user32().GetForegroundWindow() or 0

    def title(self, hwnd: int) -> str:
        # Unlike GetWindowText, this never waits for the window, which may be busy or be Voxa's own.
        text = ctypes.create_unicode_buffer(512)
        user32().InternalGetWindowText(hwnd, text, len(text))
        return text.value

    def is_console(self, hwnd: int) -> bool:
        """A classic console window. Windows says it belongs to the program running in it, such as python.exe."""
        name = ctypes.create_unicode_buffer(64)
        user32().GetClassNameW(hwnd, name, len(name))
        return name.value == "ConsoleWindowClass"

    def process(self, hwnd: int) -> str:
        """The file name of the program that owns the window, or "" when it is gone."""
        with _open_process(self.process_id(hwnd)) as process:
            path, size = ctypes.create_unicode_buffer(32_768), wintypes.DWORD(32_768)
            if not process or not _kernel32().QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                return ""
            return PureWindowsPath(path.value).name

    def process_id(self, hwnd: int) -> int:
        process_id = wintypes.DWORD()
        user32().GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        return process_id.value

    def refuses_keys(self, hwnd: int) -> bool:
        """True for a window running as administrator, unless Voxa does too. True when Windows will not say."""
        if _is_admin(_kernel32().GetCurrentProcess()):
            return False
        with _open_process(self.process_id(hwnd)) as process:
            return not process or _is_admin(process) is not False

    def reacts(self, hwnd: int, limit_s: float) -> bool:
        """False when the window does nothing for this long, because its app is frozen."""
        ctypes.set_last_error(0)
        answered = user32().SendMessageTimeoutW(hwnd, 0, 0, 0, 0, round(limit_s * 1000), ctypes.byref(ctypes.c_size_t()))
        return bool(answered) or ctypes.get_last_error() != _ERROR_TIMEOUT

    def bring_to_front(self, hwnd: int) -> None:
        if user32().IsIconic(hwnd):
            user32().ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        # Windows lets a program change the front window only if it made the last key press.
        send_keys((MASK_KEY, True), (MASK_KEY, False))
        user32().SetForegroundWindow(hwnd)


@contextmanager
def _open_process(process_id: int):
    handle = _kernel32().OpenProcess(0x1000, False, process_id) if process_id else None  # limited information only
    try:
        yield handle
    finally:
        if handle:
            _kernel32().CloseHandle(handle)


def _is_admin(process: int) -> bool | None:
    """None when Windows does not allow the question, which is what happens for an administrator's program."""
    token, elevated, size = wintypes.HANDLE(), wintypes.DWORD(), wintypes.DWORD()
    if not _advapi32().OpenProcessToken(process, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        return None
    try:
        known = _advapi32().GetTokenInformation(token, 20, ctypes.byref(elevated), 4, ctypes.byref(size))
        return bool(elevated.value) if known else None
    finally:
        _kernel32().CloseHandle(token)


# Where the focus is inside an app, through Windows UI Automation

class Automation:
    """Asks UI Automation questions on one thread of its own, because another app may answer slowly or never."""

    def __init__(self):
        self._questions: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def ask(self, question: Callable[[object], object], limit_s: float) -> object | None:
        """What `question(uiautomation)` returns, or None when it fails. Raises TimeoutError when it takes too long."""
        self._start()
        answer: queue.SimpleQueue = queue.SimpleQueue()
        self._questions.put((question, answer, time.monotonic() + limit_s))
        try:
            found = answer.get(timeout=limit_s)
        except queue.Empty:
            raise TimeoutError from None
        if isinstance(found, TimeoutError):
            raise found
        return found

    def _start(self) -> None:
        with self._lock:
            if not self._thread:
                self._thread = threading.Thread(target=self._answer, name="voxa-automation", daemon=True)
                self._thread.start()

    def _answer(self) -> None:
        library = self._load()
        while True:
            question, answer, too_late = self._questions.get()
            try:
                answer.put(question(library) if library and time.monotonic() < too_late else None)
            except TimeoutError as error:
                answer.put(error)
            except Exception as error:  # noqa: BLE001
                log.info("UI Automation did not answer: %s", type(error).__name__)
                answer.put(None)

    def _load(self):
        try:
            import uiautomation

            uiautomation.InitializeUIAutomationInCurrentThread()
            uiautomation.Logger.SetLogFile("")  # it would write a log file next to the app
            uiautomation.GetFocusedControl()    # the first call is the slow one
            return uiautomation
        except Exception as error:  # noqa: BLE001
            log.warning("UI Automation is not available: %s", type(error).__name__)
            return None


_EDITOR_CLASSES = ("monaco", "inputarea", "native-edit-context")  # of VS Code


def in_vs_code_terminal(class_names: Iterable[str]) -> bool | None:
    """Reads the class names from the focused control outwards. None when they do not tell."""
    for name in class_names:
        if "xterm" in name or "terminal" in name:
            return True
        if any(part in name for part in _EDITOR_CLASSES):
            return False
    return None


def _focused_control(library):
    """What has the focus. A browser or VS Code that was just opened first shows only its empty outer frame.

    The question itself makes it prepare the rest, which takes a moment.
    """
    for _ in range(READY_TRIES):
        control = library.GetFocusedControl()
        if not control or control.ClassName != _CHROMIUM_FRAME:
            return control
        time.sleep(READY_PAUSE_S)
    raise TimeoutError("the app is not ready to answer")


def _focus_class_names(library, process_id: int) -> list[str]:
    """The class names of the focused control and what it sits in. Empty when another app has the focus."""
    control, names = _focused_control(library), []
    if not control or control.ProcessId != process_id:
        return names
    while control and len(names) < 12:
        names.append(control.ClassName.lower())
        if in_vs_code_terminal(names) is not None:
            break
        control = control.GetParentControl()
    return names


_CHROMIUM_FRAME = "View"
READY_TRIES, READY_PAUSE_S = 10, 0.02
TEXT_PARENTS = 5  # how far out to look when the focused control itself has no text


def _highlighted(library, process_id: int) -> str | None:
    """The highlighted text where the focus is. "" means nothing is highlighted, None that the app does not say."""
    control = _focused_control(library)
    for _ in range(1 + TEXT_PARENTS):
        if not control or control.ProcessId != process_id:
            return None
        if control.IsPassword:
            return ""  # an answer, so that nobody tries another way
        pattern = control.GetPattern(library.PatternId.TextPattern)
        if pattern:
            text = _text_of(pattern.GetSelection())
            if not text.strip() and any(part in control.ClassName.lower() for part in _EDITOR_CLASSES):
                return None  # VS Code's editor always says this, also when text is highlighted
            return text
        control = control.GetParentControl()
    return None


def _text_of(ranges: Iterable) -> str:
    """The text of all the highlighted pieces, but no more than it takes to see that it is too long."""
    text = ""
    for piece in ranges:
        more = piece.GetText(MAX_CHARS + 1) or ""
        text = f"{text}\n{more}" if text and more else text or more
        if too_long(text):
            break
    return text


class WindowsDesktop:
    def __init__(self, screen: Screen | None = None, automation: Automation | None = None,
                 sleep: Callable[[float], None] = time.sleep, clipboard: "WindowsClipboard | None" = None,
                 clock: Callable[[], float] = time.monotonic):
        self._screen, self._automation = screen or Screen(), automation or Automation()
        self._sleep, self._clock = sleep, clock
        self._clipboard = clipboard or WindowsClipboard()
        self._copying = threading.Lock()  # held until the user's clipboard is back
        self._active = 0  # the window that `activate` brought to the front; keys go nowhere else

    def warm_up(self) -> None:
        """Load UI Automation ahead of time. Call it after the QApplication exists, because both set the screen scaling."""
        def load() -> None:
            with suppress(TimeoutError):
                self._automation.ask(lambda library: None, 30)

        threading.Thread(target=load, daemon=True).start()

    def foreground(self) -> Target:
        hwnd = self._screen.front()
        process = self._process(hwnd)
        terminal = is_terminal(process) or (process.lower() == VS_CODE and self._vs_code_terminal(hwnd))
        return Target(hwnd, process, app_name(process, self._screen.title(hwnd)), terminal)

    def activate(self, target: Target) -> bool:
        if not target.hwnd or self._process(target.hwnd) != target.process:  # closed, or its number is used again
            return False
        if self._screen.refuses_keys(target.hwnd):
            return False
        try:
            in_front = self._bring_to_front(target.hwnd)
            self._active = target.hwnd if in_front else 0
            return in_front
        except OSError as error:  # Windows refused the key presses this needs
            log.warning("The window could not be brought back: %s", type(error).__name__)
            return False

    def press_paste(self) -> None:
        """Raises OSError when nothing was pressed, or when the app is frozen and has not read the clipboard yet."""
        front = self._ready_window()
        keys = [_CTRL, _V]
        if self._process(front).lower() in SHIFT_PASTE_TERMINALS:
            keys = [_CTRL, _SHIFT, _V]
        self._screen.send_keys(*((key, True) for key in keys), *((key, False) for key in reversed(keys)))
        if not self._screen.reacts(front, REACT_S):
            raise TimeoutError("the app does not react")

    def press_enter(self) -> None:
        self._ready_window()
        self._screen.send_keys((_ENTER, True), (_ENTER, False))

    def _ready_window(self) -> int:
        """The window in front, once no shortcut key is held. The user may have switched windows meanwhile."""
        self._wait_for_release()
        front = self._screen.front()
        if self._active and front != self._active:
            raise OSError("another window came to the front")
        return front

    def selection(self, target: Target) -> str | None:
        """Raises VoxaError when the highlighted text is too long to edit, or when there is no answer in time.

        Taking "no answer" for "nothing highlighted" would write new text over the highlight.
        """
        too_late = self._clock() + (VS_CODE_S if may_copy(target) else SELECTION_S)
        process_id = self._screen.process_id(target.hwnd)
        limit_s = VS_CODE_ANSWER_S if may_copy(target) else SELECTION_S

        def automation() -> str | None:
            try:
                return self._automation.ask(lambda library: _highlighted(library, process_id), limit_s)
            except TimeoutError:
                if may_copy(target):  # a copy can still tell
                    return None
                raise

        try:
            return read_selection(target, automation, copy=lambda: self._copy_in_time(target, too_late))
        except TimeoutError as error:
            raise VoxaError(TOO_SLOW) from error

    def _copy_in_time(self, target: Target, too_late: float) -> str | None:
        """Copy on another thread, which still puts the clipboard back when VS Code answers after the time is up.

        Raises TimeoutError when it could not find out.
        """
        if not self._copying.acquire(blocking=False):  # the last copy is still being cleaned up
            raise TimeoutError
        answer: queue.SimpleQueue = queue.SimpleQueue()

        def work() -> None:
            try:
                self._copy_highlight(target, too_late, answer.put)
            except Exception as error:  # noqa: BLE001
                log.warning("Copying the highlighted text failed: %s", type(error).__name__)
                answer.put(TimeoutError())  # not read when the answer was already given
            finally:
                self._copying.release()

        threading.Thread(target=work, name="voxa-copy", daemon=True).start()
        try:
            found = answer.get(timeout=max(0, too_late - self._clock()) + COPY_MARGIN_S)
        except queue.Empty:
            raise TimeoutError from None
        if isinstance(found, TimeoutError):
            raise found
        return found

    def _copy_highlight(self, target: Target, too_late: float, tell: Callable[[str | None], None]) -> None:
        """Gives the answer to `tell` before it puts the clipboard back, which may take longer."""
        if not self._wait_until(lambda: not self._held(), too_late - self._clock()):
            raise TimeoutError
        before = self._clipboard.snapshot()
        number = self._clipboard.sequence()  # after the snapshot, because reading can make an app add its data
        if not self._in_editor(target):
            raise TimeoutError
        # From here to the key press nothing may be slow, or the focus could have moved to a terminal.
        if self._held() or self._clipboard.sequence() != number or self._clock() >= too_late:
            raise TimeoutError

        def copied() -> bool:
            return self._clipboard.sequence() != number and self._copied_by(target)

        try:
            self._screen.send_keys((_CTRL, True), (_C, True), (_C, False), (_CTRL, False))
            if self._wait_until(copied, too_late - self._clock()):
                tell(copied_highlight(*self._clipboard.read_copy()))
            elif self._screen.reacts(target.hwnd, COPY_MARGIN_S / 2):
                tell(None)  # VS Code is not busy, so there was nothing to copy
            else:
                tell(TimeoutError())
        finally:
            self._undo_copy(before, copied)

    def _in_editor(self, target: Target) -> bool:
        """The focus is still in the same VS Code window, and surely not in its terminal."""
        now = self.foreground()
        return now.hwnd == target.hwnd and may_copy(now)

    def _copied_by(self, target: Target) -> bool:
        owner = self._clipboard.owner()
        return bool(owner) and self._screen.process_id(owner) == self._screen.process_id(target.hwnd)

    def _undo_copy(self, before: object, copied: Callable[[], bool]) -> None:
        """Put the user's clipboard back, also when VS Code copies late. What anyone else copied stays."""
        def by_hand() -> bool:  # with Ctrl down, the next copy may be the user's own
            return self._screen.key_is_down(_CTRL) or self._screen.key_is_down(_RIGHT_CTRL)

        self._wait_until(lambda: copied() or by_hand(), LATE_COPY_S)
        if not copied():
            return
        for tries_left in reversed(range(RESTORE_TRIES)):
            try:
                self._clipboard.restore(before)
                return
            except (OSError, VoxaError):
                if not tries_left:
                    raise

    def _bring_to_front(self, hwnd: int) -> bool:
        self._wait_for_release()
        if self._screen.front() == hwnd:
            return True
        self._screen.bring_to_front(hwnd)
        if not self._wait_until(lambda: self._screen.front() == hwnd, IN_FRONT_S):
            return False
        self._sleep(0.05)  # the window still has to give its text box the focus
        return self._screen.front() == hwnd

    def _process(self, hwnd: int) -> str:
        process = self._screen.process(hwnd)
        return "conhost.exe" if not is_terminal(process) and self._screen.is_console(hwnd) else process

    def _vs_code_terminal(self, hwnd: int) -> bool:
        process_id = self._screen.process_id(hwnd)
        try:
            names = self._automation.ask(lambda library: _focus_class_names(library, process_id), FOCUS_CHECK_S)
        except TimeoutError:
            names = None
        return in_vs_code_terminal(names or []) is not False  # not sure means terminal, the safe answer

    def _wait_for_release(self) -> None:
        """Wait until no Ctrl, Shift, Alt or Windows key is down, or Ctrl + V could become Windows + V."""
        if not self._wait_until(lambda: not self._held(), KEYS_RELEASED_S):
            # Still held: release them for the user. The unassigned key keeps the Start menu closed.
            self._screen.send_keys((MASK_KEY, True), (MASK_KEY, False), *((key, False) for key in self._held()))

    def _held(self) -> list[int]:
        return [key for key in _MODIFIERS if self._screen.key_is_down(key)]

    def _wait_until(self, done: Callable[[], bool], limit_s: float, step_s: float = 0.01) -> bool:
        for _ in range(round(limit_s / step_s)):
            if done():
                return True
            self._sleep(step_s)
        return done()


# The clipboard

_CF_UNICODETEXT = 13
# These are handles to pictures, palettes or an app's own objects, not memory that can be copied. Windows makes the
# picture ones again from the DIB format, which is copied.
_HANDLE_FORMATS = {2, 3, 9, 14, 0x80, 0x81, 0x82, 0x83, 0x8E, *range(0x200, 0x400)}
_APP_LINKS = {"DataObject", "Ole Private Data"}  # they point into the app that copied
_NOT_FOR_MONITORS = "ExcludeClipboardContentFromMonitorProcessing"
_NOT_IN_HISTORY = ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")
_CHROMIUM_DATA = "Chromium Web Custom MIME Data Format"  # what a page, or VS Code, adds for itself
_NO = bytes(4)  # the number 0
_MOVEABLE = 0x0002
_FILES = 15
_MOST_USEFUL = (_CF_UNICODETEXT, _FILES)  # and HTML: always kept, however slow the app is
_USEFUL_NAMES = ("HTML Format", "Rich Text Format", "PNG")
_PICTURES = (8, 17)

Contents = list[tuple[int, bytes]]


def can_copy_format(number: int, name: str) -> bool:
    return number not in _HANDLE_FORMATS and name not in _APP_LINKS


class WindowsClipboard:
    def snapshot(self) -> Contents:
        """Everything on the clipboard that can be copied: text, pictures, files, HTML and so on.

        Some apps make each format only when asked, which can be slow. The most useful ones are read first, and the
        rest only while there is time.
        """
        found: dict[int, bytes] = {}
        with _open_clipboard():
            too_late, names, number = time.monotonic() + SNAPSHOT_S, {}, 0
            while number := user32().EnumClipboardFormats(number):
                name = _format_name(number)
                if can_copy_format(number, name):
                    names[number] = name
            for number in sorted(names, key=lambda number: _usefulness(number, names[number])):
                if _usefulness(number, names[number]) > 0 and time.monotonic() >= too_late:
                    log.warning("Not every format on the clipboard could be saved in time")
                    break
                data = _read_format(number)
                if data or names[number] == _NOT_FOR_MONITORS:  # for this one, being there is what counts
                    found[number] = data or _NO
        return [(number, found[number]) for number in names if number in found]  # apps take the first one they know

    def restore(self, snapshot: Contents) -> None:
        """Put a snapshot back. Windows clipboard history has seen it before, so it is not added again."""
        marks = [(number, _NO) for number in map(_format_number, _NOT_IN_HISTORY)] if snapshot else []
        marked = {number for number, _ in marks}
        _replace([item for item in snapshot if item[0] not in marked] + marks, skip_refused=True)

    def write_text(self, text: str) -> None:
        data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
        marks = [(_format_number(name), _NO) for name in (_NOT_FOR_MONITORS, *_NOT_IN_HISTORY)]
        _replace([*marks, (_CF_UNICODETEXT, data)])

    def read_text(self) -> str | None:
        with _open_clipboard():
            data = _read_format(_CF_UNICODETEXT)
        return _decode(data)

    def read_copy(self) -> tuple[str | None, bytes | None]:
        """The text, and what a Chromium app such as VS Code noted next to it."""
        with _open_clipboard():
            data, custom = _read_format(_CF_UNICODETEXT), _read_format(_format_number(_CHROMIUM_DATA))
        return _decode(data), custom

    def sequence(self) -> int:
        """A number that changes with every change to the clipboard."""
        return user32().GetClipboardSequenceNumber()

    def owner(self) -> int:
        """The window that copied last, or 0. Voxa's own is gone right after it wrote, so that counts as 0."""
        return user32().GetClipboardOwner() or 0


def _usefulness(number: int, name: str) -> int:
    """0 for the formats that must be kept, then 1, 2 and 3."""
    if number in _MOST_USEFUL or name in ("HTML Format", _NOT_FOR_MONITORS):
        return 0
    return 1 if name in _USEFUL_NAMES else 2 if number in _PICTURES else 3


def _decode(data: bytes | None) -> str | None:
    if data is None:
        return None
    return data[:len(data) // 2 * 2].decode("utf-16-le", "surrogatepass").split("\0", 1)[0]


@contextmanager
def _open_clipboard():
    """Other apps hold the clipboard for moments at a time, so try for half a second.

    Writing needs a window as the owner. It lives only as long as the clipboard is open, because Windows sends the
    owner messages later, and nobody would answer them.
    """
    window = user32().CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, wintypes.HWND(-3), None, None, None)
    try:
        for _ in range(CLIPBOARD_TRIES):
            if user32().OpenClipboard(window):
                break
            time.sleep(CLIPBOARD_PAUSE_S)
        else:
            raise VoxaError("Another app is using the clipboard. Please try again.")
        try:
            yield
        finally:
            user32().CloseClipboard()
    finally:
        if window:
            user32().DestroyWindow(window)


def _replace(contents: Contents, skip_refused: bool = False) -> None:
    with _open_clipboard():
        if not user32().EmptyClipboard():
            raise _last_error()
        for number, data in contents:
            try:
                _write_format(number, data)
            except OSError:
                if not skip_refused:
                    raise
                log.warning("Windows refused one format of the clipboard")


def _format_name(number: int) -> str:
    """The name of a format an app registered, or "" for the ones built into Windows."""
    name = ctypes.create_unicode_buffer(256)
    return name.value if number >= 0xC000 and user32().GetClipboardFormatNameW(number, name, len(name)) else ""


def _format_number(name: str) -> int:
    return user32().RegisterClipboardFormatW(name)


def _read_format(number: int) -> bytes | None:
    handle = user32().GetClipboardData(number)
    size = _kernel32().GlobalSize(handle) if handle else 0
    address = _kernel32().GlobalLock(handle) if size else None
    if not address:
        return None
    try:
        return ctypes.string_at(address, size)
    finally:
        _kernel32().GlobalUnlock(handle)


def _write_format(number: int, data: bytes) -> None:
    handle = _kernel32().GlobalAlloc(_MOVEABLE, len(data))
    address = _kernel32().GlobalLock(handle) if handle else None
    if not address:
        raise _last_error()
    ctypes.memmove(address, data, len(data))
    _kernel32().GlobalUnlock(handle)
    if not user32().SetClipboardData(number, handle):  # on success, the memory belongs to Windows
        error = _last_error()
        _kernel32().GlobalFree(handle)
        raise error
