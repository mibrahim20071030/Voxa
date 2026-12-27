"""Details of the windows that the acceptance tests do not cover."""
import os
import threading
from datetime import date, datetime, timedelta

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # draw in memory, so no window opens on the screen

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeyEvent, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

from voxa.store import Store
from voxa.types import Mode, Phase, Settings, Snippet, State, VoxaError
from voxa.ui import theme
from voxa.ui.home_page import clock_time, day_name
from voxa.ui.key_names import in_order, name_from_codes
from voxa.ui.main_window import MainWindow
from voxa.ui.pill import Pill
from voxa.ui.services import Services
from voxa.ui.settings_page import microphone_choices
from voxa.ui.setup_window import SetupWindow
from voxa.ui.stats_page import duration
from voxa.ui.widgets import Field

CTRL, SHIFT, ALT = 0x11, 0x10, 0x12  # Windows virtual key codes
RIGHT_SIDE = 0x100  # what Windows adds to the scan code of the right Ctrl and Alt


@pytest.fixture(scope="module", autouse=True)
def qt():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "voxa.db", lambda: datetime(2026, 1, 14, 12, 0).astimezone())


@pytest.fixture
def calls():
    return []


@pytest.fixture
def services(calls):
    return Services(
        microphones=lambda: ["Desk microphone"], has_key=lambda provider: False, save_key=lambda provider, key: None,
        set_autostart=calls.append, shortcut_problem=lambda keys, other: "Taken." if "C" in keys else "",
        shortcuts_changed=lambda: calls.append("changed"), choose_folder=lambda: "", copy_text=calls.append,
    )


@pytest.fixture
def show():
    opened = []

    def show_window(window):
        opened.append(window)
        window.show()
        settle()
        return window

    yield show_window
    for window in opened:
        window.hide()
        window.deleteLater()
    settle()


@pytest.fixture
def window(show, store, services):
    return show(MainWindow(store, services))


def settle():
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()


def find(window, name):
    settle()
    return next(widget for widget in window.findChildren(QWidget, name) if widget.isVisible())


def seen(window, name):
    settle()
    return any(widget.isVisible() for widget in window.findChildren(QWidget, name))


def click(window, name):
    QTest.mouseClick(find(window, name), Qt.MouseButton.LeftButton)
    settle()


def key(widget, down, qt_key, virtual_key=0, scan=1):
    """Send a key the way Windows reports it."""
    kind = QEvent.Type.KeyPress if down else QEvent.Type.KeyRelease
    none = Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(widget, QKeyEvent(kind, qt_key, none, scan, virtual_key, 0))


# Shortcut keys


@pytest.mark.parametrize(
    ("virtual_key", "scan", "name"),
    [
        (CTRL, 0x1D, "Left Ctrl"), (CTRL, 0x1D | RIGHT_SIDE, "Right Ctrl"), (ALT, 0x38, "Alt"), (ALT, 0x38 | RIGHT_SIDE, "Right Alt"),
        (SHIFT, 0x2A, "Shift"), (SHIFT, 0x36, "Shift"), (0x5B, 1, "Windows"), (0x5C, 1, "Windows"), (0x31, 2, "1"), (0x74, 1, "F5"),
        (0x25, 0x4B | RIGHT_SIDE, "Left"), (0x25, 0x4B, "Numpad 4"), (0xFF, 1, ""),
    ],
)
def test_windows_key_codes_become_the_names_in_the_contract(virtual_key, scan, name):
    assert name_from_codes(virtual_key, scan) == name


def test_the_default_shortcuts_are_already_in_the_order_new_keys_get():
    for keys in (Settings().dictate_keys, Settings().write_keys):
        assert in_order(list(reversed(keys))) == keys


def test_keys_pressed_in_the_window_become_the_new_shortcut(window, store, calls):
    listening = []
    window.shortcut_listening.connect(listening.append)
    window.show_page("settings")
    click(window, "shortcut_dictate")
    button = find(window, "shortcut_dictate")
    key(button, True, Qt.Key.Key_Control, CTRL, 0x1D | RIGHT_SIDE)
    key(button, True, Qt.Key.Key_Tab, 0x09)  # Tab belongs to the shortcut while another key is held
    assert not seen(window, "shortcut_save")
    key(button, False, Qt.Key.Key_Tab, 0x09)
    key(button, False, Qt.Key.Key_Control, CTRL, 0x1D | RIGHT_SIDE)
    click(window, "shortcut_save")
    assert store.settings().dictate_keys == ("Right Ctrl", "Tab")
    assert calls == ["changed"]
    assert listening == [True, False]


def test_escape_stops_changing_a_shortcut(window, store):
    window.show_page("settings")
    click(window, "shortcut_write")
    key(find(window, "shortcut_write"), True, Qt.Key.Key_Escape, 0x1B)
    assert not seen(window, "shortcut_cancel")
    assert store.settings() == Settings()


def test_a_refresh_leaves_new_keys_that_are_not_saved_yet(window):
    window.show_page("settings")
    click(window, "shortcut_dictate")
    find(window, "shortcut_dictate").capture(("Left Ctrl", "F9"))
    window.refresh()
    assert seen(window, "shortcut_save")


def test_reset_fills_in_both_defaults_and_saves_them_together(window, store, calls):
    changed = {"dictate_keys": ("Left Ctrl", "F9"), "write_keys": ("Left Ctrl", "F8")}
    store.update_settings(**changed)
    window.show_page("settings")
    click(window, "shortcut_reset")
    assert store.settings() == Settings(**changed)
    click(window, "shortcut_save")
    assert store.settings() == Settings()
    assert calls == ["changed"]


# The pill


def test_the_pill_uses_no_timer_once_it_is_hidden(show):
    pill = show(Pill())
    pill.show_state(State(Phase.RECORDING, Mode.DICTATE))
    assert pill._wave.is_moving()
    pill.show_state(State(Phase.WORKING, Mode.DICTATE))
    assert not pill._wave.is_moving()
    pill.show_state(State(Phase.RECORDING, Mode.DICTATE))
    pill.show_state(State(Phase.IDLE))
    pill.set_level(1.0)
    assert not pill._wave.is_moving() and not pill._goes_away.isActive()


def test_a_message_on_the_pill_goes_away_but_not_during_the_next_recording(show):
    pill = show(Pill())
    pill.show_state(State(Phase.FAILED, Mode.WRITE, "Try again."))
    assert pill._goes_away.isActive()
    pill.show_state(State(Phase.RECORDING, Mode.WRITE))
    assert not pill._goes_away.isActive()


def test_the_pill_can_be_told_from_another_thread(show):
    pill = show(Pill())
    pill.show_state(State(Phase.IDLE))
    thread = threading.Thread(target=pill.show_state, args=(State(Phase.WORKING),))
    thread.start()
    thread.join()
    assert not pill.isVisible()  # nothing is touched until the main thread gets to it
    settle()
    assert pill.isVisible()


# The window


def test_the_theme_changes_every_open_window_at_once(window):
    window.show_page("settings")
    click(window, "theme_dark")
    dark = window.grab().toImage().pixelColor(window.width() // 2, 5)
    click(window, "theme_light")
    light = window.grab().toImage().pixelColor(window.width() // 2, 5)
    assert (dark.name(), light.name()) == (theme.DARK.bg, theme.LIGHT.bg)


def test_the_sidebar_shrinks_to_icons_in_a_small_window(window):
    window.resize(1000, 700)
    wide = find(window, "nav_home").width()
    window.resize(600, 700)
    assert find(window, "nav_home").width() < wide


def test_every_button_has_a_name_a_screen_reader_can_say(window, store):
    store.add_entry(Mode.DICTATE, "Word", "hello", 1.0)
    store.add_word("Voxa")
    store.save_snippet(Snippet("hi", "hello there"))
    for page in ("home", "dictionary", "snippets", "stats", "models", "settings"):
        window.show_page(page)
        settle()
        nameless = [b.objectName() for b in window.findChildren(QAbstractButton) if not (b.text() or b.accessibleName())]
        assert nameless == []


def test_a_long_history_is_built_while_scrolling(window, store):
    entries = [store.add_entry(Mode.DICTATE, "Word", f"entry {number}", 1.0) for number in range(200)]
    window.refresh()
    oldest = f"history_{entries[0].id}"
    assert not window.findChildren(QWidget, oldest)
    bar = window._pages["home"].verticalScrollBar()
    for _ in range(20):
        bar.setValue(bar.maximum())
        settle()
    assert window.findChildren(QWidget, oldest)


def test_clearing_the_history_can_be_undone(window, store):
    entry = store.add_entry(Mode.DICTATE, "Word", "Keep me", 1.0)
    window.show_page("settings")
    click(window, "history_clear")
    assert store.history() == []
    click(window, "undo_button")
    assert store.history() == [entry]


def test_editing_a_snippet_replaces_it(window, store):
    store.save_snippet(Snippet("hi", "hello"))
    window.show_page("snippets")
    click(window, "snippet_edit_hi")
    find(window, "snippet_paste").setText("hello there")
    click(window, "snippet_save")
    assert store.snippets() == [Snippet("hi", "hello there")]


def test_a_typed_key_is_forgotten_when_leaving_the_page(window):
    window.show_page("models")
    click(window, "model_claude")
    field = find(window, "api_key")
    field.setText("not-a-real-key")
    window.show_page("home")
    assert field.text() == ""


def test_the_start_switch_goes_back_when_windows_refuses(window, store, services):
    def refuse(on):
        raise OSError

    services.set_autostart = refuse
    window.show_page("settings")
    click(window, "toggle_start_with_windows")
    assert find(window, "toggle_start_with_windows").isChecked()
    assert store.settings().start_with_windows


def test_an_unplugged_microphone_stays_in_the_list(services):
    names = [value for _, value in microphone_choices(services, "Old headset")]
    assert names == ["", "Desk microphone", "Old headset"]

    def broken():
        raise VoxaError("No microphone.")

    services.microphones = broken
    assert [value for _, value in microphone_choices(services, "")] == [""]


# Setup


def test_closing_the_setup_window_counts_as_skipping_once(show, store, services):
    setup = show(SetupWindow(store, services))
    results = []
    setup.finished.connect(results.append)
    setup.close()
    setup.close()
    assert results == [False]
    assert store.settings().setup_done


def test_setup_listens_to_the_microphone_only_in_the_first_step(show, store, services):
    setup = SetupWindow(store, services)
    listening = []
    setup.listening.connect(listening.append)
    show(setup)
    click(setup, "setup_next")
    click(setup, "setup_back")
    setup.hide()
    assert listening == [True, False, True, False]


def test_the_practice_box_is_ready_for_a_paste(show, store, services):
    setup = show(SetupWindow(store, services))
    setup.activateWindow()
    click(setup, "setup_next")
    assert setup.focusWidget() is setup._boxes[1]


# Words on the screen


def test_days_times_and_durations_read_naturally():
    today = date(2026, 1, 14)
    assert [day_name(today - timedelta(days=back), today) for back in (0, 1, 2, 30)] == [
        "Today", "Yesterday", "Monday, January 12", "December 15, 2025"]
    assert [clock_time(datetime(2026, 1, 14, hour, 5)) for hour in (0, 9, 12, 23)] == ["12:05 AM", "9:05 AM", "12:05 PM", "11:05 PM"]
    assert [duration(minutes) for minutes in (0, 17, 60, 129)] == ["0 min", "17 min", "1 h", "2 h 9 min"]


@pytest.mark.parametrize("before, after", [("light", "dark"), ("dark", "light")])
def test_typed_text_can_be_read_after_the_theme_changes(qt, before, after):
    window = QWidget()
    theme.use(before)
    theme.dress(window)
    field = Field("any", "Any", parent=window)
    window.show()
    theme.use(after)
    qt.processEvents()
    assert field.palette().color(QPalette.ColorRole.Text).name() == theme.colors().ink
    theme.use("light")
