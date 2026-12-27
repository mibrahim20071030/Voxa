"""Paste text into the window the user started in, and put their clipboard back afterwards."""
import logging
import re
import time
from collections.abc import Callable
from enum import StrEnum

from voxa.types import Target, VoxaError

log = logging.getLogger(__name__)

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
    before = _snapshot(clipboard)
    now = desktop.foreground()  # again, because the snapshot may take a moment and the user may have moved on
    if now.hwnd != target.hwnd:
        clipboard.write_text(text)
        return PasteResult.COPIED
    if now.is_terminal:  # VS Code's terminal and editor share one window
        text = _BREAKS_AT_END.sub("", text)
    if not _paste_and_restore(text, before, desktop, clipboard, wait):
        return PasteResult.COPIED
    if press_enter and desktop.foreground().hwnd == target.hwnd:
        try:
            desktop.press_enter()
        except OSError as error:  # the text is in its place, so this is still a good paste
            log.warning("Enter could not be pressed: %s", type(error).__name__)
    return PasteResult.PASTED


def _snapshot(clipboard) -> object | None:
    """What the user copied, or None when another app does not let go of the clipboard. The new words matter more."""
    try:
        return clipboard.snapshot()
    except (OSError, VoxaError) as error:
        log.warning("The clipboard could not be saved: %s", type(error).__name__)
        return None


def _paste_and_restore(text: str, before: object | None, desktop, clipboard, wait: Callable[[float], None]) -> bool:
    """False when the keys could not be pressed there, or the app did not react to them.

    The text then stays on the clipboard, so it is not lost.
    """
    try:
        clipboard.write_text(text)
    except BaseException:
        if before is not None:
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


def _put_back(text: str, before: object | None, clipboard) -> None:
    """Restore the clipboard, unless the user copied something else in the meantime."""
    if before is None:
        return
    try:
        if clipboard.read_text() == text:
            clipboard.restore(before)
    except (OSError, VoxaError):
        pass  # another app holds the clipboard; the paste itself worked
