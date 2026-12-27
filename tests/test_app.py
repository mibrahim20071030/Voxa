"""How the parts are joined. Every outside part is a fake, and no window reaches the screen."""
import io
import os
import wave

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QAbstractButton, QApplication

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


@pytest.fixture(scope="module")
def qt():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def make(qt, tmp_path):
    made = []

    def build(setup_done=True, speech_error=None, recorder=None, **settings):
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
            play=lambda name: calls.append(name), run=lambda work: work())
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
