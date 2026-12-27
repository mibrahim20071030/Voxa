"""The download window by itself. Nothing reaches the screen."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from voxa.store import Store
from voxa.ui.download_window import DownloadWindow


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make(qt, tmp_path):
    store, made = Store(tmp_path / "voxa.db"), []

    def build(*parts):
        window = DownloadWindow(store, parts or ("speech", "writing"))
        window.show()
        made.append(window)
        return window

    yield build
    for window in made:
        window.close()
    store.close()


def button(window, name):
    return window.findChild(QAbstractButton, name)


def texts(window):
    return [label.text() for label in window.findChildren(QLabel) if label.isVisible()]


def test_it_shows_how_far_each_model_is(make):
    window = make()
    window.show_progress("speech", 410_000_000, 912_000_000)
    assert "410 MB of 912 MB" in texts(window) and "Waiting" in texts(window)
    assert not button(window, "download_retry").isVisible()


def test_voxa_opens_as_soon_as_speech_is_ready(make):
    window, left = make(), []
    window.left.connect(left.append)
    assert not button(window, "download_open").isVisible()
    window.show_ready("speech")
    button(window, "download_open").click()
    assert left == [True]


def test_only_the_writing_model_never_holds_voxa_up(make):
    window = make("writing")
    assert button(window, "download_open").isVisible() and "Speech model" not in texts(window)


def test_a_problem_shows_what_to_do_until_the_download_goes_on(make):
    window, tries = make(), []
    window.retried.connect(lambda: tries.append(1))
    window.show_problem("speech", "The download stopped.")
    assert "The download stopped." in texts(window)
    button(window, "download_retry").click()
    assert tries == [1]
    window.show_progress("speech", 1, 2)
    assert "The download stopped." not in texts(window) and not button(window, "download_retry").isVisible()


def test_closing_it_is_not_the_same_as_going_on(make):
    window, left = make(), []
    window.left.connect(left.append)
    window.close()
    assert left == [False]
