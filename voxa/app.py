"""Joins every part of Voxa into one app. `main` is what the Voxa icon starts.

Threads: Qt and all windows live on the main one. Anything that may take a moment (the microphone, models, the
clipboard, clean-up) runs on another, and comes back through a Qt signal.
"""
import io
import logging
import math
import struct
import sys
import threading
import wave
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from typing import Protocol

from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog

from voxa.autostart import set_autostart
from voxa.controller import Controller
from voxa.downloads import ModelDownloads, Progress
from voxa.keys import KeyStore
from voxa.paths import data_folder
from voxa.shortcut_rules import problem_with
from voxa.shortcuts import ShortcutMatcher
from voxa.single import NAME, QUIT, claim, listen
from voxa.store import Store
from voxa.text import clean
from voxa.types import Phase, Settings, State, VoxaError
from voxa.ui.download_window import DownloadWindow
from voxa.ui.main_window import MainWindow
from voxa.ui.pill import Pill
from voxa.ui.services import Services
from voxa.ui.setup_window import SetupWindow
from voxa.ui.tray import Tray

log = logging.getLogger(__name__)

HIDDEN = "--hidden"  # Windows starts Voxa with this, so only the icon near the clock appears
PURGE_EVERY_MS = 60 * 60 * 1000
NOTHING = "nothing"  # the action of a shortcut that is paused
SPEECH_BROKE = "Speech could not be started. Restart Voxa, and install it again if that does not help."
DOWNLOAD_BROKE = "Something went wrong with the download, so restart Voxa and try again."


def in_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="voxa-work", daemon=True).start()


class WatchedStore(Store):
    """Tells the app when a setting changed, whichever page or thread changed it."""

    on_change: Callable[[Settings, Settings], None] = staticmethod(lambda before, after: None)

    def update_settings(self, **changes) -> Settings:
        before = self.settings()
        after = super().update_settings(**changes)
        self.on_change(before, after)
        return after


class PausedMatcher:
    """Stands in for the shortcuts while the user picks new keys, or while setup listens to the microphone.

    Letting go of Windows or Alt still counts as an action, because the hook then keeps the Start menu closed.
    """

    def __init__(self):
        self.held: set[str] = set()

    def feed(self, key: str, down: bool) -> str | None:
        if down:
            self.held.add(key)
            return None
        self.held.discard(key)
        return NOTHING if key in ("Left Windows", "Right Windows", "Left Alt") else None

    def reset(self) -> None:
        self.held.clear()


class Downloads(Protocol):
    """What Voxa still has to download, in two parts: "speech" and "writing"."""

    def missing(self, part: str) -> bool: ...

    def get(self, part: str, on_progress: Progress) -> None: ...


class Closing(Exception):
    """Voxa is closing, so the download stops. The next launch continues it."""


@dataclass
class Parts:
    """Everything outside Voxa's own windows. Tests pass fakes."""

    store: WatchedStore
    keys: KeyStore
    recorder: object
    live: object
    desktop: object
    clipboard: object
    writer: object
    server: object
    hook: Callable[[object, Callable[[str], None], Callable[[], None]], object]  # makes the keyboard hook
    load_speech: Callable[[], None]
    autostart: Callable[[bool], None]
    play: Callable[[str], None]  # "start" or "stop"
    downloads: Downloads
    run: Callable[[Callable[[], None]], None] = in_background


class VoxaApp(QObject):
    _settings_changed = Signal(object, object)
    _download_moved = Signal(str, object, object)  # part, done, total; a number in a signal would stop at 2 GB
    _download_ended = Signal(str, str)  # part, what went wrong or ""

    def __init__(self, parts: Parts):
        super().__init__()
        self._parts, self._store = parts, parts.store
        self._paused: set[str] = set()  # who wants the shortcuts quiet: "settings", "setup"
        self._away = False  # True while the user is in another app, where the shortcuts must work
        self._setup: SetupWindow | None = None
        self._setup_wants_sound = False
        self._setup_sound = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voxa-setup")  # one at a time, in order
        self._phase = Phase.IDLE
        self._speech_ready = threading.Event()
        self._downloads: DownloadWindow | None = None  # while there is one, it comes before the main window
        self._downloading: set[str] = set()
        self._closing = False

        self.pill = Pill()
        self.controller = Controller(
            recorder=parts.recorder, live=parts.live, desktop=parts.desktop, clipboard=parts.clipboard, store=parts.store,
            writer=parts.writer, on_state=self._on_state, on_level=self.pill.set_level, run=parts.run)
        self.hook = parts.hook(self._matcher(), self._on_action, self.controller.cancel)
        self._services = self._make_services()
        self.window = MainWindow(self._store, self._services)
        self.tray = Tray(self._store)

        self.pill.cancelled.connect(lambda: parts.run(self.controller.cancel))
        self.window.setup_requested.connect(self.open_setup)
        self.window.shortcut_listening.connect(lambda on: self._pause("settings", on))
        self.tray.opened.connect(self.open_window)
        self.tray.settings_opened.connect(self._open_settings)
        self.tray.prompt_toggled.connect(self._set_prompt_mode)
        self.tray.quit_requested.connect(lambda: QCoreApplication.exit(0))  # quit() would close setup as if skipped
        self._settings_changed.connect(self._follow_settings)
        self._download_moved.connect(self._show_progress)
        self._download_ended.connect(self._after_download)
        self._store.on_change = self._settings_changed.emit
        QGuiApplication.instance().applicationStateChanged.connect(self._follow_focus)
        self._purging = QTimer(self, interval=PURGE_EVERY_MS)
        self._purging.timeout.connect(lambda: parts.run(self._purge))

    # Starting and stopping

    def start(self, hidden: bool = False) -> None:
        self.tray.show()
        self._has_speech = not self._parts.downloads.missing("speech")
        if self._has_speech:
            self._parts.run(self._get_ready)
        self._parts.run(self._purge)
        self._purging.start()
        try:
            self.hook.start()
        except VoxaError as error:
            self.pill.show_state(State(Phase.FAILED, message=str(error)))
        if not self._has_speech:  # also when Windows started Voxa, because nothing works without it
            self._show_downloads("speech")
        elif not self._store.settings().setup_done:
            self.open_setup()
            self._get_writing_model()
        elif self._writing_model_missing() and not hidden:
            self._show_downloads("writing")
        else:
            self._get_writing_model()
            if not hidden:
                self.open_window()

    def quit(self) -> None:
        QCoreApplication.exit(0)

    def stop(self) -> None:
        self._closing = True
        QGuiApplication.instance().applicationStateChanged.disconnect(self._follow_focus)
        self._store.on_change = lambda before, after: None
        self.tray.hide()
        self.pill.hide()
        self.hook.stop()
        self.controller.cancel()
        self._setup_sound.shutdown()
        self._parts.server.stop()
        self._store.close()

    def _get_ready(self) -> None:
        """Do the slow first steps now, so that the first dictation is as quick as the others."""
        for step in (self._parts.desktop.warm_up,
                     lambda: clean("Hello", exact=False, words=["Voxa"], snippets=[], files=[])):
            try:
                step()
            except Exception as error:  # noqa: BLE001 - only a slower first use
                log.warning("Warming up failed: %s", type(error).__name__)
        try:
            self._parts.load_speech()
        except Exception as error:  # noqa: BLE001 - else nobody would hear about it, and the writing model would wait
            log.error("Speech could not be started: %s", type(error).__name__)
            message = str(error) if isinstance(error, VoxaError) else SPEECH_BROKE
            self.pill.show_state(State(Phase.FAILED, message=message))
        self._speech_ready.set()  # also after a failure: the writing model does not need speech
        if self._store.settings().writing_model == "local" and not self._parts.downloads.missing("writing"):
            self._parts.server.start()  # after speech, which must get its place on the GPU first

    def _purge(self) -> None:
        try:
            if self._store.purge():
                self.window.refresh()
        except VoxaError as error:
            log.warning("Removing old history failed: %s", error)

    # Downloading the models

    def _writing_model_missing(self) -> bool:
        return self._store.settings().writing_model == "local" and self._parts.downloads.missing("writing")

    def _show_downloads(self, first: str) -> None:
        """Show the download window, and download `first`. After speech comes the writing model, if it is needed."""
        needed = {"speech": not self._has_speech, "writing": self._writing_model_missing()}
        self._make_downloads(tuple(part for part in needed if needed[part]))
        self.window.hide()
        _bring_up(self._downloads)
        self._download(first)

    def _make_downloads(self, parts: tuple[str, ...]) -> None:
        self._drop_downloads()
        self._downloads = DownloadWindow(self._store, parts)
        self._downloads.retried.connect(lambda: self._download("writing" if self._has_speech else "speech"))
        self._downloads.left.connect(self._leave_downloads)

    def _drop_downloads(self) -> None:
        if self._downloads:
            self._downloads.hide()
            self._downloads.deleteLater()
            self._downloads = None

    def _get_writing_model(self) -> None:
        if self._writing_model_missing():
            self._download("writing")

    def _download(self, part: str) -> None:
        if part in self._downloading:
            return
        self._downloading.add(part)

        def progress(done: int, total: int) -> None:
            if self._closing:
                raise Closing
            self._download_moved.emit(part, done, total)

        def work() -> None:
            problem = ""
            try:
                self._parts.downloads.get(part, progress)
            except Closing:
                return
            except VoxaError as error:
                problem = str(error)
            except Exception as error:  # noqa: BLE001 - else the window would wait for ever
                log.error("A download failed: %s", type(error).__name__)
                problem = DOWNLOAD_BROKE
            if not self._closing:
                self._download_ended.emit(part, problem)

        self._parts.run(work)

    def _show_progress(self, part: str, done: int, total: int) -> None:
        if self._downloads:
            self._downloads.show_progress(part, done, total)
        if self._setup and part == "writing":
            self._setup.show_writing_model(min(99, done * 100 // total))  # 100 hides it, and unpacking comes after

    def _after_download(self, part: str, problem: str) -> None:
        self._downloading.discard(part)
        if self._setup and part == "writing":
            self._setup.show_writing_model(100)  # hides the bar, also after a problem, which the next window shows
        if problem:
            if not self._downloads:
                self._make_downloads((part,))
            self._downloads.show_problem(part, problem)
            if part == "speech":
                _bring_up(self._downloads)
        elif part == "speech":
            self._after_speech()
        else:
            self._after_writing_model()

    def _after_speech(self) -> None:
        self._has_speech = True
        self._downloads.show_ready("speech")
        self._parts.run(self._get_ready)
        if not self._store.settings().setup_done:
            self._drop_downloads()
            self.open_setup()
        elif not self._writing_model_missing():
            self._finish_downloads()
        self._get_writing_model()

    def _after_writing_model(self) -> None:
        if self._speech_ready.is_set() and self._store.settings().writing_model == "local":  # else `_get_ready` starts it
            self._parts.server.start()
        self._finish_downloads()

    def _finish_downloads(self) -> None:
        """Go on to the main window, unless the user closed the download window."""
        watched = self._downloads is not None and self._downloads.isVisible()
        self._drop_downloads()
        if watched:
            self.open_window()

    def _leave_downloads(self, opens: bool) -> None:
        """The user is done with the window. Without speech it comes back, because nothing works before that."""
        if self._has_speech:
            self._drop_downloads()
        if opens:
            self.open_window()

    # Windows

    def open_window(self) -> None:
        if self._setup:
            _bring_up(self._setup)
        elif self._downloads:
            self.window.hide()
            _bring_up(self._downloads)
        else:
            _bring_up(self.window)

    def _open_settings(self) -> None:
        self.window.show_page("settings")
        self.open_window()

    def open_setup(self) -> None:
        if not self._setup:
            self._setup = SetupWindow(self._store, self._services)
            self._setup.listening.connect(self._setup_listens)
            self._setup.finished.connect(self._setup_finished)
        self.window.hide()
        _bring_up(self._setup)

    def _setup_finished(self, _practised: bool) -> None:
        self._setup.deleteLater()  # Qt waits until it has closed itself
        self._setup = None
        self.open_window()

    def _setup_listens(self, on: bool) -> None:
        self._setup_wants_sound = on
        self._pause("setup", on)
        self._switch_setup_sound()

    def _switch_setup_sound(self) -> None:
        """The microphone is on only while the user looks at the microphone step."""
        on, level = self._setup_wants_sound and not self._away, self._setup.set_level

        def switch() -> None:
            try:
                if on:
                    self.controller.lend_microphone(level)
                else:
                    self.controller.take_back_microphone()
                    level(0)
            except VoxaError as error:
                self.pill.show_state(State(Phase.FAILED, message=str(error)))

        self._setup_sound.submit(switch)

    def _follow_focus(self, state: Qt.ApplicationState) -> None:
        """In another app the shortcuts work, whatever was left open in Voxa. Back in Voxa, that goes on."""
        away = state != Qt.ApplicationState.ApplicationActive
        if away == self._away:
            return
        self._away = away
        if self._paused:
            self.hook.matcher = self._matcher()
        if self._setup and self._setup_wants_sound:
            self._switch_setup_sound()

    # Recording. Called from other threads, so these return at once.

    def _on_action(self, action: str) -> None:
        if action != NOTHING:
            self.controller.handle(action)

    def _on_state(self, state: State) -> None:
        before, self._phase = self._phase, state.phase
        self.hook.active = state.phase in (Phase.RECORDING, Phase.WORKING)
        self.pill.show_state(state)
        if (before == Phase.RECORDING) != (state.phase == Phase.RECORDING) and self._store.settings().sounds:
            self._parts.play("start" if state.phase == Phase.RECORDING else "stop")
        if before == Phase.WORKING:
            self.window.refresh()

    # Settings

    def _matcher(self) -> object:
        if self._paused and not self._away:
            return PausedMatcher()
        settings = self._store.settings()
        return ShortcutMatcher({"dictate": settings.dictate_keys, "write": settings.write_keys})

    def _pause(self, who: str, on: bool) -> None:
        self._paused = self._paused | {who} if on else self._paused - {who}
        self.hook.matcher = self._matcher()

    def _set_prompt_mode(self, on: bool) -> None:
        self._store.update_settings(prompt_mode=on)
        self.window.refresh()

    def _follow_settings(self, before: Settings, after: Settings) -> None:
        if before.writing_model == after.writing_model:
            return
        if after.writing_model != "local":
            self._parts.run(self._parts.server.stop)  # frees about 3 GB of the graphics card
        elif self._writing_model_missing():
            if self._has_speech:  # else it follows by itself
                self._show_downloads("writing")
        elif self._speech_ready.is_set():  # else `_get_ready` starts it
            self._parts.server.start()

    def _make_services(self) -> Services:
        return Services(
            microphones=self._microphones,
            has_key=self._has_key,
            save_key=self._parts.keys.set,
            set_autostart=self._parts.autostart,
            shortcut_problem=problem_with,
            shortcuts_changed=lambda: self._pause("settings", False),
            choose_folder=lambda: QFileDialog.getExistingDirectory(self.window, "Choose your project folder"),
            copy_text=lambda text: QGuiApplication.clipboard().setText(text),
        )

    def _microphones(self) -> list[str]:
        try:
            return self._parts.recorder.microphones()
        except VoxaError:
            return []  # Settings then offers only the Windows default

    def _has_key(self, provider: str) -> bool:
        try:
            return self._parts.keys.get(provider) is not None
        except VoxaError:
            return False


def _bring_up(window) -> None:
    window.showNormal() if window.isMinimized() else window.show()
    window.raise_()
    window.activateWindow()


# The real parts


def play_sound(name: str) -> None:
    """A short, soft tone: higher when recording starts, lower when it stops."""
    def play() -> None:
        import winsound

        winsound.PlaySound(tone(660 if name == "start" else 440), winsound.SND_MEMORY | winsound.SND_NODEFAULT)

    in_background(play)


def tone(pitch: int, seconds: float = 0.09, rate: int = 22_050) -> bytes:
    count = int(seconds * rate)
    samples = (0.15 * math.sin(math.pi * i / count) * math.sin(2 * math.pi * pitch * i / rate) for i in range(count))
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"".join(struct.pack("<h", int(32_767 * sample)) for sample in samples))
    return file.getvalue()


def start_with_windows(on: bool) -> None:
    """Only for the installed app: from the source code there is no Voxa.exe for Windows to start."""
    if getattr(sys, "frozen", False):
        set_autostart(on, f'"{sys.executable}" {HIDDEN}')


def real_parts(store: WatchedStore) -> Parts:
    from voxa.audio import MicrophoneRecorder
    from voxa.desktop import WindowsClipboard, WindowsDesktop
    from voxa.live import LiveTranscriber
    from voxa.shortcuts import KeyboardHook
    from voxa.speech import CohereTranscriber, SileroDetector
    from voxa.writing.base import post_json
    from voxa.writing.server import LocalServer
    from voxa.writing.writer import Writer

    transcriber, detector = CohereTranscriber(), SileroDetector()
    keys, server, clipboard = KeyStore(), LocalServer(), WindowsClipboard()

    def load_speech() -> None:
        detector.load()
        transcriber.load()

    return Parts(
        store=store, keys=keys, recorder=MicrophoneRecorder(lambda: store.settings().microphone),
        live=LiveTranscriber(transcriber, detector), desktop=WindowsDesktop(clipboard=clipboard), clipboard=clipboard,
        writer=Writer(store, keys, server.model, post_json), server=server, hook=KeyboardHook, load_speech=load_speech,
        autostart=start_with_windows, play=play_sound, downloads=ModelDownloads(data_folder()))


def _log_to_file() -> None:
    """Names of errors only. No part of Voxa logs what was said, the clipboard or a key."""
    handler = RotatingFileHandler(data_folder() / "voxa.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=[handler])


class Outside(QObject):
    """What other programs ask of Voxa. The questions come in on other threads."""

    opened = Signal()  # Voxa was started a second time
    quit_asked = Signal()  # the installer is about to change Voxa's files


def main() -> int:
    outside = Outside()
    if not claim(NAME, outside.opened.emit):
        return 0
    listen(QUIT, outside.quit_asked.emit)
    data_folder().mkdir(parents=True, exist_ok=True)
    _log_to_file()
    qt = QApplication(sys.argv)
    qt.setApplicationName("Voxa")
    qt.setQuitOnLastWindowClosed(False)
    try:
        store = WatchedStore(data_folder() / "voxa.db")
    except VoxaError as error:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.critical(None, "Voxa", str(error))
        return 1
    app = VoxaApp(real_parts(store))
    outside.opened.connect(app.open_window)
    outside.quit_asked.connect(app.quit)
    try:
        start_with_windows(store.settings().start_with_windows)
    except VoxaError as error:  # a company rule may forbid it, and Voxa works without it
        log.warning("Starting with Windows could not be set: %s", error)
    app.start(hidden=HIDDEN in sys.argv)
    code = qt.exec()
    app.stop()
    return code


if __name__ == "__main__":
    sys.exit(main())
