"""Paste text into the window the user started in, and put their clipboard back afterwards."""
import re
import time
from collections.abc import Callable
from enum import StrEnum

from voxa.types import Target, VoxaError

PASTE_WAIT_S = 0.4  # apps read the clipboard a moment after Ctrl + V
_BREAKS_AT_END = re.compile(r"[\r\n\v\f\x85\u2028\u2029]\s*\Z")


class PasteResult(StrEnum):
    PASTED = "pasted"
    COPIED = "copied"


def paste(text: str, target: Target, desktop, clipboard, *, press_enter: bool = False,
          wait: Callable[[float], None] = time.sleep) -> PasteResult:
    if target.is_terminal:
        text = _BREAKS_AT_END.sub("", text)  # a line break at the end could run a command
    if not desktop.activate(target):
        clipboard.write_text(text)
        return PasteResult.COPIED
    if not _paste_and_restore(text, desktop, clipboard, wait):
        return PasteResult.COPIED
    if press_enter and desktop.foreground().hwnd == target.hwnd:  # the user may have moved on during the wait
        desktop.press_enter()
    return PasteResult.PASTED


def _paste_and_restore(text: str, desktop, clipboard, wait: Callable[[float], None]) -> bool:
    """False when Windows refused the key press. The text then stays on the clipboard, so it is not lost."""
    before = clipboard.snapshot()
    try:
        clipboard.write_text(text)
    except BaseException:
        clipboard.restore(before)  # it may have been emptied already
        raise
    try:
        desktop.press_paste()
        wait(PASTE_WAIT_S)
    except OSError:
        return False
    except BaseException:
        _put_back(text, before, clipboard)
        raise
    _put_back(text, before, clipboard)
    return True


def _put_back(text: str, before: object, clipboard) -> None:
    """Restore the clipboard, unless the user copied something else in the meantime."""
    try:
        if clipboard.read_text() == text:
            clipboard.restore(before)
    except (OSError, VoxaError):
        pass  # another app holds the clipboard; the paste itself worked
