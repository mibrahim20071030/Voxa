"""Starting Voxa with Windows, through the current user's Run key. No administrator rights needed."""
from contextlib import suppress
from typing import Protocol

from voxa.types import VoxaError

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Voxa"


class Registry(Protocol):
    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None: ...  # raises FileNotFoundError when it is not there


class WindowsRegistry:
    """The real Run key of the current user."""

    def set(self, name: str, value: str) -> None:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)


def set_autostart(enabled: bool, command: str, registry: Registry | None = None) -> None:
    registry = registry or WindowsRegistry()
    try:
        if enabled:
            registry.set(VALUE_NAME, command)
        else:
            with suppress(FileNotFoundError):
                registry.delete(VALUE_NAME)
    except OSError as error:
        raise VoxaError("Windows did not let Voxa change whether it starts with Windows, so try again later.") from error
