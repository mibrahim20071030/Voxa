"""Finding the highlighted text: which way of asking may be used, and what the answers mean. No Windows calls here."""
import json
import struct
from collections.abc import Callable

from voxa.types import Target, VoxaError

COPY_FROM = "code.exe"  # VS Code, the only app that may be sent Ctrl + C
MAX_CHARS = 32_000      # about 8,000 tokens, which is as much as the cloud models are allowed to send back
TOO_LONG = "The highlighted text is too long to edit, so highlight less of it and try again."
TOO_SLOW = "Voxa could not see in time whether text is highlighted. Let go of the keys and try again."


def read_selection(target: Target, automation: Callable[[], str | None], copy: Callable[[], str | None]) -> str | None:
    """The highlighted text, or None when there is none or the app does not say.

    Raises VoxaError when it is too long. Writing new text instead would replace the whole highlight, and so would
    an edit of only its first part.
    """
    text = automation()
    if text is not None and may_copy(target) and "\n\N{HORIZONTAL ELLIPSIS}" in text:
        raise VoxaError(TOO_LONG)  # VS Code leaves out the middle of a long highlight and puts this mark there
    if text is None and may_copy(target):
        text = copy()
    if text is None:
        return None
    if too_long(text):
        raise VoxaError(TOO_LONG)
    return text.replace("\r\n", "\n").replace("\r", "\n")  # Word ends its paragraphs with \r


def may_copy(target: Target) -> bool:
    """Never in a terminal, where Ctrl + C stops the running program."""
    return target.process.lower() == COPY_FROM and not target.is_terminal


def too_long(text: str) -> bool:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2 > MAX_CHARS  # counted the way Windows does


def copied_highlight(text: str | None, custom: bytes | None) -> str | None:
    """What VS Code copied, or None unless its own note says that one piece of text was highlighted.

    With nothing highlighted it copies the whole line, and with several cursors the line of each.
    """
    try:
        note = json.loads(_custom_data(custom or b"")["vscode-editor-data"])
        highlighted = note["isFromEmptySelection"] is False and note.get("multicursorText") is None
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError, struct.error):
        return None
    return text if highlighted else None


def _custom_data(data: bytes) -> dict[str, str]:
    """Chromium's clipboard format for a page's own data: sizes as 32-bit numbers, and names and values as UTF-16."""
    size, count = struct.unpack_from("<II", data)
    data, place, found = data[4:4 + size], 4, {}
    for _ in range(count):
        name, place = _string(data, place)
        found[name], place = _string(data, place)
    return found


def _string(data: bytes, place: int) -> tuple[str, int]:
    """The string at `place`, and where the next one starts: at a multiple of 4."""
    (length,), start = struct.unpack_from("<I", data, place), place + 4
    end = start + length * 2
    if end > len(data):
        raise ValueError("the string is cut off")
    return data[start:end].decode("utf-16-le"), (end + 3) // 4 * 4
