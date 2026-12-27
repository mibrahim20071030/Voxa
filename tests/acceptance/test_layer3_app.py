"""Layer 3: the window, the recording pill, the menu near the clock and the first setup do what the user expects."""
import os
from datetime import datetime, timedelta

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # draw in memory, so no window opens on the screen

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QLineEdit, QWidget

from voxa.store import Store
from voxa.types import Mode, Phase, Settings, Snippet, State
from voxa.ui.main_window import MainWindow
from voxa.ui.pill import Pill
from voxa.ui.services import Services
from voxa.ui.setup_window import SetupWindow
from voxa.ui.tray import Tray

COPY_PROBLEM = "Left Ctrl + C is already used for copy. Choose other keys."


class FakeClock:
    """A clock that only moves when a test moves it."""

    def __init__(self):
        self.now = datetime(2026, 1, 14, 12, 0).astimezone()

    def __call__(self):
        return self.now


class FakeOutside:
    """Stands in for Windows and the key store, and remembers what the app asked for."""

    def __init__(self):
        self.keys = {}
        self.autostart = []
        self.checked = []
        self.shortcut_changes = 0
        self.copied = []

    def shortcut_problem(self, keys, other):
        self.checked.append((keys, other))
        return COPY_PROBLEM if "C" in keys else ""

    def shortcuts_changed(self):
        self.shortcut_changes += 1

    def services(self):
        return Services(
            microphones=lambda: ["Desk microphone", "Built-in microphone"],
            has_key=lambda provider: provider in self.keys,
            save_key=self.keys.__setitem__,
            set_autostart=self.autostart.append,
            shortcut_problem=self.shortcut_problem,
            shortcuts_changed=self.shortcuts_changed,
            choose_folder=lambda: "",
            copy_text=self.copied.append,
        )


@pytest.fixture(scope="module")
def qt():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)  # voxa/app.py has to set this too
    return app


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def store(tmp_path, clock):
    return Store(tmp_path / "voxa.db", clock)


@pytest.fixture
def outside():
    return FakeOutside()


@pytest.fixture
def show(qt):
    """Shows a window for one test and removes it afterwards."""
    opened = []

    def show_window(window):
        opened.append(window)
        window.show()
        return window

    yield show_window
    for window in opened:
        window.hide()
        window.deleteLater()
    settle()


@pytest.fixture
def window(show, store, outside):
    return show(MainWindow(store, outside.services()))


def settle():
    """Let Qt finish redrawing and drop the widgets it has replaced."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def visible(window, name):
    settle()
    return any(widget.isVisible() for widget in window.findChildren(QWidget, name))


def find(window, name):
    assert visible(window, name), f"{name} is not on the screen"
    return next(widget for widget in window.findChildren(QWidget, name) if widget.isVisible())


def click(window, name):
    widget = find(window, name)
    assert widget.isEnabled(), f"{name} cannot be clicked"
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    settle()


def type_into(window, name, text):
    field = find(window, name)
    field.clear()
    QTest.keyClicks(field, text)
    settle()


def texts(widget):
    """Every piece of text the user can see inside a widget."""
    settle()
    parts = [widget, *widget.findChildren(QWidget)]
    return {part.text() for part in parts if isinstance(part, (QLabel, QAbstractButton)) and part.isVisible() and part.text()}


# The main window


@pytest.mark.parametrize(
    ("page", "something_on_it"),
    [
        ("home", "history_search"), ("dictionary", "word_input"), ("snippets", "snippet_say"),
        ("stats", None), ("models", "model_local"), ("settings", "theme_light"),
    ],
)
def test_every_sidebar_button_opens_its_page(window, store, page, something_on_it):
    store.add_entry(Mode.DICTATE, "Word", "hello", 1.0)
    window.refresh()
    window.show_page("home" if page != "home" else "settings")
    click(window, f"nav_{page}")
    assert window.current_page() == page
    if something_on_it:
        assert visible(window, something_on_it)


def test_the_stats_page_shows_how_many_words_were_dictated(window, store):
    store.add_entry(Mode.DICTATE, "Word", " ".join(["word"] * 123), 60.0)
    window.refresh()
    click(window, "nav_stats")
    assert any("123" in text for text in texts(window))


def test_home_shows_new_dictations_and_search_filters_them(window, store, clock):
    login = store.add_entry(Mode.DICTATE, "Claude Code", "Fix the login page", 2.0)
    clock.now += timedelta(minutes=1)
    letter = store.add_entry(Mode.WRITE, "Word", "Thank you for your help", 2.0)
    window.refresh()
    assert window.current_page() == "home"
    assert visible(window, f"history_{login.id}") and visible(window, f"history_{letter.id}")
    type_into(window, "history_search", "LOGIN")
    assert visible(window, f"history_{login.id}") and not visible(window, f"history_{letter.id}")
    type_into(window, "history_search", "")
    assert visible(window, f"history_{login.id}") and visible(window, f"history_{letter.id}")


def test_a_deleted_dictation_comes_back_with_undo(window, store):
    entry = store.add_entry(Mode.DICTATE, "Word", "Keep me", 1.0)
    window.refresh()
    assert not visible(window, "undo_button")
    click(window, f"history_delete_{entry.id}")
    assert store.history() == []
    assert not visible(window, f"history_{entry.id}")
    click(window, "undo_button")
    assert store.history() == [entry]
    assert visible(window, f"history_{entry.id}")


def test_the_copy_button_copies_that_dictation(window, store, outside):
    entry = store.add_entry(Mode.DICTATE, "Word", "Copy me", 1.0)
    window.refresh()
    click(window, f"history_copy_{entry.id}")
    assert outside.copied == ["Copy me"]


def test_the_dictate_and_prompt_switch_on_home_is_saved(window, store):
    click(window, "mode_prompt")
    assert store.settings().prompt_mode is True
    click(window, "mode_dictate")
    assert store.settings().prompt_mode is False


def test_each_shortcut_hint_disappears_once_that_shortcut_was_used(window, store):
    # The dictation shortcut is Left Ctrl + Windows, and the writing one is Left Ctrl + Shift + Alt.
    hints = " ".join(texts(find(window, "shortcut_hints")))
    assert "Windows" in hints and "Shift" in hints
    store.update_settings(used_dictate=True)
    window.refresh()
    hints = " ".join(texts(find(window, "shortcut_hints")))
    assert "Windows" not in hints and "Shift" in hints
    store.update_settings(used_write=True)
    window.refresh()
    assert not visible(window, "shortcut_hints")


def test_closing_the_window_hides_it_and_voxa_keeps_running(qt, window):
    still_running = 42

    def close_then_check():
        window.close()
        QTimer.singleShot(0, lambda: qt.exit(still_running))

    QTimer.singleShot(0, close_then_check)
    assert qt.exec() == still_running  # if closing the window ended the app, this would be 0
    assert not window.isVisible()
    window.show()
    assert visible(window, "nav_home")


# Settings


@pytest.mark.parametrize(
    ("button", "field", "before", "after"),
    [
        ("theme_dark", "theme", "light", "dark"), ("theme_light", "theme", "dark", "light"),
        ("keep_7", "history_days", 30, 7), ("keep_30", "history_days", 7, 30), ("keep_0", "history_days", 7, 0),
    ],
)
def test_theme_and_history_choices_are_saved(window, store, button, field, before, after):
    store.update_settings(**{field: before})
    window.refresh()
    click(window, "nav_settings")
    click(window, button)
    assert getattr(store.settings(), field) == after


@pytest.mark.parametrize("field", ["start_with_windows", "sounds", "exact_words", "prompt_mode", "press_enter"])
def test_every_switch_shows_its_setting_and_saves_at_once(window, store, field):
    click(window, "nav_settings")
    original = getattr(Settings(), field)
    assert find(window, f"toggle_{field}").isChecked() is original
    for expected in (not original, original):
        click(window, f"toggle_{field}")
        assert getattr(store.settings(), field) is expected
        assert find(window, f"toggle_{field}").isChecked() is expected


def test_the_start_with_windows_switch_also_tells_windows(window, outside):
    click(window, "nav_settings")
    outside.autostart.clear()
    click(window, "toggle_start_with_windows")
    click(window, "toggle_start_with_windows")
    assert outside.autostart == [False, True]


def press_new_keys(window, name, keys):
    """Click a shortcut, then hand it the keys the way the key listener does."""
    button = find(window, name)
    click(window, name)
    button.capture(keys)


@pytest.mark.parametrize(("name", "field"), [("shortcut_dictate", "dictate_keys"), ("shortcut_write", "write_keys")])
def test_new_shortcut_keys_are_kept_only_after_save(window, store, outside, name, field):
    new_keys = ("Left Ctrl", "F9")
    click(window, "nav_settings")
    press_new_keys(window, name, new_keys)
    assert store.settings() == Settings()
    assert outside.shortcut_changes == 0
    click(window, "shortcut_save")
    assert store.settings() == Settings(**{field: new_keys})
    assert outside.shortcut_changes == 1


def test_cancel_keeps_the_old_shortcut(window, store, outside):
    click(window, "nav_settings")
    press_new_keys(window, "shortcut_dictate", ("Left Ctrl", "F9"))
    click(window, "shortcut_cancel")
    assert store.settings() == Settings()
    assert outside.shortcut_changes == 0


def test_a_clashing_shortcut_shows_why_and_cannot_be_saved(window, store, outside):
    click(window, "nav_settings")
    press_new_keys(window, "shortcut_dictate", ("Left Ctrl", "C"))
    assert (("Left Ctrl", "C"), Settings().write_keys) in outside.checked  # compared with the other shortcut
    assert COPY_PROBLEM in texts(window)
    assert not any(save.isVisible() and save.isEnabled() for save in window.findChildren(QWidget, "shortcut_save"))
    assert store.settings() == Settings()


# Dictionary and snippets


def test_words_can_be_added_and_removed(window, store):
    click(window, "nav_dictionary")
    type_into(window, "word_input", "PySide6")
    click(window, "word_add")
    assert store.words() == ["PySide6"]
    click(window, "word_remove_PySide6")
    assert store.words() == []
    assert not visible(window, "word_remove_PySide6")


def test_snippets_can_be_added_and_removed(window, store):
    click(window, "nav_snippets")
    type_into(window, "snippet_say", "run the checks")
    type_into(window, "snippet_paste", "Run all the checks.")
    click(window, "snippet_save")
    assert store.snippets() == [Snippet("run the checks", "Run all the checks.")]
    click(window, "snippet_remove_run the checks")
    assert store.snippets() == []
    assert not visible(window, "snippet_remove_run the checks")


@pytest.mark.parametrize(
    ("page", "typed", "button"),
    [
        ("dictionary", {"word_input": "pyside6"}, "word_add"),
        ("snippets", {"snippet_say": "Run The Checks", "snippet_paste": "Something else."}, "snippet_save"),
    ],
)
def test_adding_a_duplicate_shows_an_error_and_saves_nothing(window, store, page, typed, button):
    store.add_word("PySide6")
    store.save_snippet(Snippet("run the checks", "Run all the checks."))
    window.refresh()
    click(window, f"nav_{page}")
    for name, text in typed.items():
        type_into(window, name, text)
    before = texts(window)
    click(window, button)
    assert texts(window) - before, "no error message appeared"
    assert store.words() == ["PySide6"]
    assert store.snippets() == [Snippet("run the checks", "Run all the checks.")]


# Models and API keys


@pytest.mark.parametrize("provider", ["claude", "gemini", "deepseek"])
def test_a_cloud_model_is_used_only_after_its_key_is_saved(window, store, outside, provider):
    click(window, "nav_models")
    click(window, f"model_{provider}")
    assert store.settings().writing_model == "local"
    type_into(window, "api_key", "not-a-real-key")
    field = find(window, "api_key")
    assert field.echoMode() in (QLineEdit.EchoMode.Password, QLineEdit.EchoMode.NoEcho)  # what is typed stays hidden
    click(window, "api_key_save")
    assert outside.keys == {provider: "not-a-real-key"}
    assert store.settings().writing_model == provider
    assert all(field.text() == "" for field in window.findChildren(QLineEdit, "api_key"))
    assert not any("not-a-real-key" in text for text in texts(window))


def test_a_model_with_a_saved_key_is_used_at_once_and_the_key_is_not_shown(window, store, outside):
    outside.keys["claude"] = "not-a-real-key"
    window.refresh()
    click(window, "nav_models")
    click(window, "model_claude")
    assert store.settings().writing_model == "claude"
    assert all(field.text() == "" for field in window.findChildren(QLineEdit, "api_key"))
    click(window, "model_local")
    assert store.settings().writing_model == "local"


# The recording pill


@pytest.mark.parametrize(
    ("state", "label"),
    [
        (State(Phase.RECORDING, Mode.DICTATE), "Dictate"),
        (State(Phase.RECORDING, Mode.PROMPT), "Prompt"),
        (State(Phase.RECORDING, Mode.WRITE), "Write"),
        (State(Phase.RECORDING, Mode.EDIT), "Edit"),
        (State(Phase.WORKING, Mode.DICTATE), "Working"),
        (State(Phase.COPIED, Mode.DICTATE), "Copied. Press Ctrl + V"),
        (State(Phase.FAILED, Mode.WRITE, "The model did not answer. Try again."), "The model did not answer. Try again."),
    ],
)
def test_the_pill_says_what_is_happening_and_hides_when_idle(show, state, label):
    pill = show(Pill())
    pill.show_state(state)
    assert find(pill, "pill_label").text() == label
    pill.show_state(State(Phase.IDLE))
    assert not pill.isVisible()


def test_the_pill_stays_on_top_and_never_takes_focus_from_your_app(show):
    pill = show(Pill())
    pill.show_state(State(Phase.RECORDING, Mode.DICTATE))
    assert pill.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert pill.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert pill.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)


def test_the_x_on_the_pill_cancels_the_recording(show):
    pill = show(Pill())
    cancelled = []
    pill.cancelled.connect(lambda: cancelled.append(True))
    pill.show_state(State(Phase.RECORDING, Mode.DICTATE))
    for level in (0.0, 0.5, 1.0):
        pill.set_level(level)
    assert cancelled == []
    click(pill, "pill_cancel")
    assert cancelled == [True]


# The menu near the clock


@pytest.mark.parametrize("prompt_mode", [False, True])
def test_every_item_in_the_menu_near_the_clock_does_its_job(qt, store, prompt_mode):
    store.update_settings(prompt_mode=prompt_mode)
    tray = Tray(store)
    happened = []
    tray.opened.connect(lambda: happened.append("open"))
    tray.settings_opened.connect(lambda: happened.append("settings"))
    tray.quit_requested.connect(lambda: happened.append("quit"))
    tray.prompt_toggled.connect(happened.append)
    menu = tray.contextMenu()
    actions = {action.text().replace("&", ""): action for action in menu.actions()}
    assert actions["Prompt mode"].isChecked() is prompt_mode
    for name in ("Open Voxa", "Prompt mode", "Settings", "Quit Voxa"):
        actions[name].trigger()
    assert happened == ["open", not prompt_mode, "settings", "quit"]


# First setup


@pytest.fixture
def setup(show, store, outside):
    window = show(SetupWindow(store, outside.services()))
    window.results = []
    window.finished.connect(window.results.append)
    return window


def test_setup_goes_forward_and_back_and_finishing_it_is_remembered(setup, store):
    steps = [setup.step()]
    for button in ("setup_next", "setup_next", "setup_back", "setup_next"):
        click(setup, button)
        steps.append(setup.step())
    assert steps == [0, 1, 2, 1, 2]
    assert store.settings().setup_done is False
    assert setup.results == []
    click(setup, "setup_next")
    assert setup.results == [True]
    assert store.settings().setup_done is True
    assert store.settings().used_dictate and store.settings().used_write  # both were practised, so Home shows no hints


@pytest.mark.parametrize("step", [0, 1, 2])
def test_setup_can_be_skipped_at_any_step_and_that_is_remembered(setup, store, step):
    for _ in range(step):
        click(setup, "setup_next")
    click(setup, "setup_skip")
    assert setup.results == [False]
    assert store.settings().setup_done is True
    assert not store.settings().used_dictate and not store.settings().used_write  # so Home shows the hints
