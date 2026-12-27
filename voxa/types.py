"""The data every part of Voxa shares. docs/contract.md explains how the parts connect."""
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Mode(StrEnum):
    DICTATE = "dictate"
    PROMPT = "prompt"
    WRITE = "write"
    EDIT = "edit"


@dataclass(frozen=True)
class Target:
    """The window the user was in when recording started."""

    hwnd: int
    process: str  # "WindowsTerminal.exe"
    app: str  # shown to the user: "Claude Code", "Word", "VS Code", "Browser"
    is_terminal: bool


class Phase(StrEnum):
    IDLE = "idle"
    RECORDING = "recording"
    WORKING = "working"
    COPIED = "copied"
    FAILED = "failed"


@dataclass(frozen=True)
class State:
    phase: Phase
    mode: Mode | None = None
    message: str = ""


@dataclass(frozen=True)
class Entry:
    """One line of history. `created` has a time zone."""

    id: int
    created: datetime
    mode: Mode
    app: str
    text: str


@dataclass(frozen=True)
class Snippet:
    say: str
    paste: str


@dataclass(frozen=True)
class Settings:
    theme: str = "light"  # "light" | "dark"
    start_with_windows: bool = True
    sounds: bool = False
    microphone: str = ""  # empty = the Windows default
    exact_words: bool = False
    prompt_mode: bool = False
    press_enter: bool = False
    project_folder: str = ""
    history_days: int = 7  # 7 | 30 | 0 (forever)
    dictate_keys: tuple[str, ...] = ("Left Ctrl", "Windows")
    write_keys: tuple[str, ...] = ("Left Ctrl", "Shift", "Alt")
    writing_model: str = "local"  # "local" | "claude" | "gemini" | "deepseek"
    setup_done: bool = False
    used_dictate: bool = False
    used_write: bool = False


class VoxaError(Exception):
    """Something went wrong, and str(error) is safe to show the user."""


class ModelError(VoxaError):
    """The speech or writing model could not do its job."""
