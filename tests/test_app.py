"""How the parts are joined. Every outside part is a fake, and no window reaches the screen."""
import io
import os
import wave
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

import voxa.app
from voxa.app import NOTHING, Parts, PausedMatcher, VoxaApp, WatchedStore, tone
from voxa.shortcuts import ShortcutMatcher
from voxa.types import Phase, Target, VoxaError


class Fake:
    """Remembers every call. `answers` gives what a call returns."""

    def __init__(self, calls: list, name: str, **answers):
        self._calls, self._name, self._answers = calls, name, answers

    def __getattr__(self, step: str):
        def call(*arguments, **_):
            self._calls.append(f"{self._name}.{step}")
            answer = self._answers.get(step)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return call


class Hook:
    def __init__(self, matcher, on_action, on_escape):
        self.matcher, self.on_action, self.on_escape = matcher, on_action, on_escape
        self.active = self.running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


class FakeDownloads:
    """`parts` holds what is missing. `results` holds, for each part, what the next tries end with: None or an error."""

    def __init__(self, calls: list, parts=(), **results):
        self.calls, self.parts, self.results = calls, set(parts), results

    def missing(self, part):
        return part in self.parts

    def get(self, part, on_progress):
        self.calls.append(f"download {part}")
        on_progress(1_000_000_000, 4_000_000_000)
        problem = self.results[part].pop(0) if self.results.get(part) else None
        if problem:
            raise problem
        on_progress(4_000_000_000, 4_000_000_000)
        self.parts.discard(part)


@pytest.fixture(scope="module")
def qt():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def make(qt, tmp_path):
    made = []

    def build(setup_done=True, speech_error=None, recorder=None, missing=(), results=None, **settings):
        calls: list = []
        store = WatchedStore(tmp_path / "voxa.db")
        store.update_settings(setup_done=setup_done, **settings)

        def load_speech():
            calls.append("speech")
            if speech_error:
                raise speech_error

        clipboard = Fake(calls, "clipboard", read_text="hello")
        parts = Parts(
            store=store, keys=Fake(calls, "keys"), recorder=Fake(calls, "recorder", microphones=[], **(recorder or {})),
            live=Fake(calls, "live", finish="hello"), clipboard=clipboard, writer=Fake(calls, "writer"),
            desktop=Fake(calls, "desktop", foreground=Target(1, "notepad.exe", "notepad", False), activate=True),
            server=Fake(calls, "server"), hook=Hook, load_speech=load_speech, autostart=lambda on: None,
            play=lambda name: calls.append(name), run=lambda work: work(),
            downloads=FakeDownloads(calls, missing, **(results or {})))
        app = VoxaApp(parts)
        made.append(app)
        app.calls, app.store = calls, store
        return app

    yield build
    for app in made:
        app.stop()
        app.window.close()


def test_a_shortcut_records_and_the_next_one_pastes_and_saves(make, qt):
    app = make()
    app.start()
    app.hook.on_action("dictate")
    qt.processEvents()
    assert app.hook.active and app.pill.isVisible()
    app.hook.on_action("dictate")
    qt.processEvents()
    assert "desktop.press_paste" in app.calls
    assert [entry.text for entry in app.store.history()] == ["hello"]
    assert not app.hook.active and not app.pill.isVisible()


def test_esc_cancels_and_nothing_is_pasted(make):
    app = make()
    app.start()
    app.hook.on_action("dictate")
    app.hook.on_escape()
    assert app.controller.state.phase == Phase.IDLE and not app.hook.active
    assert "desktop.press_paste" not in app.calls


def test_the_writing_model_starts_after_the_speech_model(make):
    app = make()
    app.start()
    assert app.calls.index("speech") < app.calls.index("server.start")


def test_a_cloud_model_does_not_load_the_local_one(make):
    app = make(writing_model="claude")
    app.start()
    assert "server.start" not in app.calls


def test_choosing_another_writing_model_stops_and_starts_the_local_one(make, qt):
    app = make()
    app.start()
    app.calls.clear()
    app.store.update_settings(writing_model="gemini")
    qt.processEvents()
    assert app.calls == ["server.stop"]
    app.store.update_settings(writing_model="local")
    qt.processEvents()
    assert app.calls == ["server.stop", "server.start"]


def test_a_speech_model_that_does_not_load_is_shown(make, qt):
    app = make(speech_error=VoxaError("The speech model is missing."))
    app.start()
    qt.processEvents()
    assert app.pill.isVisible()


def test_shortcuts_pause_while_new_keys_are_picked(make):
    app = make()
    app.start()
    app.window.shortcut_listening.emit(True)
    assert isinstance(app.hook.matcher, PausedMatcher)
    app.hook.on_action(NOTHING)
    assert app.controller.state.phase == Phase.IDLE
    app.window.shortcut_listening.emit(False)
    assert isinstance(app.hook.matcher, ShortcutMatcher)


def test_saved_shortcuts_work_at_once(make):
    app = make()
    app.start()
    app.store.update_settings(dictate_keys=("Left Ctrl", "Space"))
    app._services.shortcuts_changed()
    app.hook.matcher.feed("Left Ctrl", True)
    assert app.hook.matcher.feed("Space", True) == "dictate"


def test_the_paused_matcher_keeps_the_start_menu_closed():
    matcher = PausedMatcher()
    assert matcher.feed("Left Windows", True) is None
    assert matcher.feed("Left Windows", False) == NOTHING
    assert not matcher.held


def test_first_launch_opens_setup_and_then_the_window(make, qt):
    app = make(setup_done=False)
    app.start(hidden=True)
    setup = app._setup
    assert setup.isVisible() and not app.window.isVisible()
    assert isinstance(app.hook.matcher, PausedMatcher)  # the microphone step is using the microphone
    setup.findChild(QAbstractButton, "setup_skip").click()
    qt.processEvents()
    assert app.window.isVisible() and app._setup is None
    assert isinstance(app.hook.matcher, ShortcutMatcher)
    app._setup_sound.submit(lambda: None).result()
    assert app.calls.count("recorder.start") == 1 and app.calls[-1] == "recorder.stop"


def test_setup_without_a_microphone_says_so(make, qt):
    app = make(setup_done=False, recorder={"start": VoxaError("No microphone was found.")})
    app.start()
    app._setup_sound.submit(lambda: None).result()
    qt.processEvents()
    assert app.pill.isVisible()


def test_first_launch_downloads_speech_then_opens_setup_while_the_writing_model_follows(make):
    app = make(setup_done=False, missing=("speech", "writing"), results={"writing": [VoxaError("The download stopped.")]})
    seen = []
    app._download_moved.connect(lambda part, done, total: seen.append((part, done, app._setup and app._setup._writing.text())))
    app.start()
    assert [call for call in app.calls if call in ("speech", "server.start") or call.startswith("download")] == [
        "download speech", "speech", "download writing"]
    assert app._setup.isVisible() and app._has_speech
    assert seen[0] == ("speech", 1_000_000_000, None)
    assert seen[-1] == ("writing", 1_000_000_000, "Writing model 25%")
    assert not app._setup._progress.isVisible()  # it failed, so nothing is under way


def test_a_failed_writing_model_shows_after_setup_and_can_be_tried_again(make, qt):
    app = make(setup_done=False, missing=("speech", "writing"), results={"writing": [VoxaError("The download stopped.")]})
    app.start()
    app._setup.findChild(QAbstractButton, "setup_skip").click()
    assert app._downloads.isVisible() and not app.window.isVisible()
    app.hook.on_action("dictate")  # dictation works meanwhile
    app.hook.on_action("dictate")
    assert "desktop.press_paste" in app.calls
    app._downloads.findChild(QAbstractButton, "download_retry").click()
    assert app.calls[-1] == "server.start"
    assert app.window.isVisible() and app._downloads is None


def test_without_the_writing_model_voxa_still_opens(make):
    app = make(missing=("writing",), results={"writing": [VoxaError("The disk is too full.")]})
    app.start()
    assert "speech" in app.calls and "server.start" not in app.calls
    app._downloads.findChild(QAbstractButton, "download_open").click()
    assert app.window.isVisible() and app._downloads is None


def test_a_failed_speech_model_keeps_the_download_window(make):
    app = make(missing=("speech",), results={"speech": [VoxaError("The download stopped."), None]})
    app.start(hidden=True)
    assert app._downloads.isVisible() and "speech" not in app.calls
    app._downloads.close()
    app.open_window()
    assert app._downloads.isVisible() and not app.window.isVisible()
    app._downloads.findChild(QAbstractButton, "download_retry").click()
    assert "speech" in app.calls and app.window.isVisible()


def test_an_unexpected_download_error_is_shown_too(make):
    app = make(missing=("speech",), results={"speech": [RuntimeError("secret detail")]})
    app.start()
    problem = app._downloads.findChild(QLabel, "download_problem_speech")
    assert problem.text() == voxa.app.DOWNLOAD_BROKE


def test_a_cloud_model_needs_no_writing_download(make):
    app = make(missing=("writing",), writing_model="claude")
    app.start()
    assert "download writing" not in app.calls and app.window.isVisible()


def test_choosing_the_local_model_later_downloads_it(make, qt):
    app = make(missing=("writing",), writing_model="claude")
    app.start()
    app.store.update_settings(writing_model="local")
    qt.processEvents()
    assert app.calls[-2:] == ["download writing", "server.start"]
    assert app.window.isVisible()


def test_starting_with_windows_downloads_the_writing_model_quietly(make):
    app = make(missing=("writing",))
    app.start(hidden=True)
    assert "download writing" in app.calls and "server.start" in app.calls
    assert not app.window.isVisible() and app._downloads is None


def test_closing_voxa_stops_a_download(make):
    app = make(missing=("writing",))
    app._closing = True
    app._download("writing")
    assert app._parts.downloads.missing("writing") and app._downloads is None


def test_a_second_start_only_calls_the_first_one(monkeypatch):
    asked = []
    monkeypatch.setattr(voxa.app, "claim", lambda name, on_second_start: asked.append(name) or False)
    monkeypatch.setattr(voxa.app, "data_folder", lambda: pytest.fail("the second one touched the data"))
    assert voxa.app.main() == 0
    assert asked == ["Voxa"]


def test_starting_with_windows_shows_no_window(make):
    app = make()
    app.start(hidden=True)
    assert not app.window.isVisible() and app.hook.running


def test_prompt_mode_from_the_tray_is_saved(make):
    app = make()
    app.tray.prompt_toggled.emit(True)
    assert app.store.settings().prompt_mode


@pytest.mark.parametrize("on, expected", [(True, ["start", "stop"]), (False, [])])
def test_sounds_only_play_when_switched_on(make, on, expected):
    app = make(sounds=on)
    app.start()
    app.hook.on_action("dictate")
    app.hook.on_action("dictate")
    assert [call for call in app.calls if call in ("start", "stop")] == expected


def test_the_tone_is_a_real_sound_file():
    with wave.open(io.BytesIO(tone(440))) as sound:
        assert sound.getnframes() > 1000


def test_shortcuts_work_in_other_apps_while_new_keys_are_picked(make):
    app = make()
    app.start()
    app.window.shortcut_listening.emit(True)
    app._follow_focus(Qt.ApplicationState.ApplicationInactive)
    assert isinstance(app.hook.matcher, ShortcutMatcher)
    app._follow_focus(Qt.ApplicationState.ApplicationActive)
    assert isinstance(app.hook.matcher, PausedMatcher)


def test_setup_lets_go_of_the_microphone_while_the_user_is_in_another_app(make):
    app = make(setup_done=False)
    app.start()
    app._setup_sound.submit(lambda: None).result()
    assert app.calls[-1] == "recorder.start"
    app._follow_focus(Qt.ApplicationState.ApplicationInactive)
    app._setup_sound.submit(lambda: None).result()
    assert app.calls[-1] == "recorder.stop"
    assert isinstance(app.hook.matcher, ShortcutMatcher)
    app._follow_focus(Qt.ApplicationState.ApplicationActive)
    app._setup_sound.submit(lambda: None).result()
    assert app.calls[-1] == "recorder.start"


def test_opening_setup_during_a_dictation_keeps_the_words(make):
    app = make()
    app.start()
    app.hook.on_action("dictate")
    app.open_setup()
    app._setup_sound.submit(lambda: None).result()
    assert [entry.text for entry in app.store.history()] == ["hello"]


def test_an_unexpected_speech_error_is_shown_and_the_writing_model_still_starts(make, qt):
    app = make(speech_error=OSError("a file is blocked"))
    app.start()
    qt.processEvents()
    assert app.pill.isVisible() and "server.start" in app.calls


def test_voxa_opens_when_windows_refuses_to_start_it_by_itself(monkeypatch, tmp_path, qt):
    def refuse(on):
        raise VoxaError("Windows refused.")

    started = []
    for name, stand_in in {
        "claim": lambda *_: True, "listen": lambda *_: None, "data_folder": lambda: tmp_path, "_log_to_file": lambda: None,
        "QApplication": lambda _: SimpleNamespace(
            setApplicationName=lambda _: None, setQuitOnLastWindowClosed=lambda _: None, exec=lambda: 0),
        "real_parts": lambda store: None, "start_with_windows": refuse,
        "VoxaApp": lambda parts: SimpleNamespace(
            open_window=lambda: None, quit=lambda: None, stop=lambda: None, start=lambda hidden: started.append(hidden)),
    }.items():
        monkeypatch.setattr(voxa.app, name, stand_in)
    assert voxa.app.main() == 0
    assert started
