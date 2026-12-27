"""What the windows ask the rest of Voxa to do. `app.py` fills this in, and tests pass fakes."""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Services:
    """Every function is called on the main thread, so each one has to return quickly."""

    microphones: Callable[[], list[str]]
    has_key: Callable[[str], bool]  # provider
    save_key: Callable[[str, str], None]  # provider, key
    set_autostart: Callable[[bool], None]
    shortcut_problem: Callable[[tuple[str, ...], tuple[str, ...]], str]  # keys, the other shortcut
    shortcuts_changed: Callable[[], None]
    choose_folder: Callable[[], str]  # "" when the user cancels
    copy_text: Callable[[str], None]
