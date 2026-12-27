"""The controller with real threads: cancelling at bad moments, and nothing from an old job in a new recording."""
import threading
import time

import numpy as np
import pytest

from voxa.controller import Controller
from voxa.types import ModelError, Phase, Settings, Snippet, Target, VoxaError

WORD = Target(hwnd=1, process="WINWORD.EXE", app="Word", is_terminal=False)
AUDIO = np.zeros(480, dtype=np.float32)


class Computer:
    """Plays every part around the controller. `during` runs a function inside the named step."""

    def __init__(self, **settings):
        self.current, self.during = Settings(**settings), {}
        self.content, self.pasted, self.entries, self.live_calls, self.levels = "copied earlier", [], [], [], []
        self.states, self.threads, self.saved = [], [], []
        self.on_audio = self.on_level = None
        self.controller = Controller(
            recorder=self.Recorder(self), live=self.Live(self), desktop=self, clipboard=self, store=self, writer=self,
            on_state=self.states.append, on_level=self.levels.append, run=self.run, clock=time.monotonic,
            wait=lambda seconds: self.step("wait"))

    def step(self, name):
        self.during.get(name, lambda: None)()

    def run(self, job):
        self.threads.append(threading.Thread(target=job, daemon=True))
        self.threads[-1].start()

    def join(self):
        for thread in self.threads:
            thread.join(timeout=5)
            assert not thread.is_alive()

    def press(self, action="dictate"):
        self.controller.handle(action)

    @property
    def phase(self):
        return self.controller.state.phase

    class Recorder:
        def __init__(self, computer):
            self.computer = computer

        def start(self, on_audio, on_level):
            self.computer.on_audio, self.computer.on_level = on_audio, on_level

        def stop(self):
            self.computer.step("stop")

    class Live:
        def __init__(self, computer):
            self.computer = computer

        def start(self):
            self.computer.live_calls.append("start")

        def feed(self, audio):
            self.computer.live_calls.append("feed")

        def finish(self):
            self.computer.live_calls.append("finish")
            self.computer.step("finish")
            return "Hello there."

        def cancel(self):
            self.computer.live_calls.append("cancel")

    def foreground(self):
        return WORD

    def activate(self, target):
        self.step("activate")
        return True

    def press_paste(self):
        self.pasted.append(self.content)

    def press_enter(self):
        self.pasted.append("enter")

    def selection(self, target):
        return None

    def snapshot(self):
        return self.content

    def restore(self, snapshot):
        self.content = snapshot

    def write_text(self, text):
        self.content = text
        self.step("write_text")

    def read_text(self):
        return self.content

    def settings(self):
        return self.current

    def update_settings(self, **changes):
        return self.current

    def add_entry(self, mode, app, text, seconds):
        self.step("add_entry")
        self.entries.append(text)

    def words(self):
        return []

    def snippets(self):
        return self.saved

    def prompt(self, text, files):
        return "Rewritten."

    def write(self, request):
        self.step("write")
        return "Written."


@pytest.mark.parametrize("step", ["finish", "write"])
def test_cancel_returns_at_once_while_a_model_works_and_a_new_recording_can_start(step):
    computer, working, release = Computer(), threading.Event(), threading.Event()

    def slow_model():
        working.set()
        release.wait(5)

    computer.during[step] = slow_model
    computer.press("write")
    computer.press("write")
    assert working.wait(5)
    began = time.monotonic()
    computer.controller.cancel()
    computer.press()
    assert time.monotonic() - began < 1
    computer.live_calls.clear()
    release.set()
    computer.join()
    assert computer.phase == Phase.RECORDING
    assert (computer.live_calls, computer.pasted, computer.entries) == ([], [], [])
    assert computer.content == "copied earlier"


@pytest.mark.parametrize("step", ["activate", "write_text"])
def test_cancel_just_before_the_key_press_stops_the_paste_and_restores_the_clipboard(step):
    computer = Computer(press_enter=True)
    computer.during[step] = computer.controller.cancel
    computer.press()
    computer.press()
    computer.join()
    assert (computer.pasted, computer.entries, computer.content) == ([], [], "copied earlier")
    assert computer.phase == Phase.IDLE


def test_cancel_after_the_key_press_restores_the_clipboard_and_presses_no_enter():
    computer = Computer(press_enter=True)
    computer.during["wait"] = computer.controller.cancel
    computer.press()
    computer.press()
    computer.join()
    assert (computer.pasted, computer.entries, computer.content) == (["Hello there."], [], "copied earlier")


def test_the_last_audio_counts_but_late_audio_and_levels_do_not_reach_the_next_recording():
    computer = Computer()
    computer.press()
    old_audio, old_level = computer.on_audio, computer.on_level
    old_level(0.5)
    computer.during["stop"] = lambda: old_audio(AUDIO)  # the microphone hands over its last block while stopping
    computer.press()
    computer.join()
    assert computer.live_calls == ["start", "feed", "finish"]
    computer.during.clear()
    computer.press()
    old_audio(AUDIO)
    old_level(0.9)
    assert computer.live_calls == ["start", "feed", "finish", "start"]
    assert computer.levels == [0.5]


def test_stopping_does_not_wait_for_an_audio_callback_that_waits_for_the_controller():
    computer = Computer()

    def callback_on_its_own_thread():
        thread = threading.Thread(target=computer.on_audio, args=(AUDIO,), daemon=True)
        thread.start()
        thread.join(timeout=5)
        assert not thread.is_alive()

    computer.during["stop"] = callback_on_its_own_thread
    computer.press()
    computer.press()
    computer.join()
    assert computer.pasted == ["Hello there."]


def test_when_only_saving_fails_the_message_says_the_text_was_pasted():
    computer = Computer()

    def broken():
        raise RuntimeError("Hello there.")

    computer.during["add_entry"] = broken
    computer.press()
    computer.press()
    computer.join()
    assert computer.phase == Phase.FAILED
    assert computer.controller.state.message == "Your text was pasted, but it could not be saved in the history."


def test_a_speech_model_failure_shows_its_own_message():
    computer = Computer()

    def broken():
        raise ModelError("The speech model is missing.")

    computer.during["finish"] = broken
    computer.press()
    computer.press()
    computer.join()
    assert computer.controller.state.message == "The speech model is missing."


def test_the_message_after_a_failure_can_be_closed():
    computer = Computer()
    computer.during["finish"] = lambda: 1 / 0
    computer.press()
    computer.press()
    computer.join()
    assert computer.phase == Phase.FAILED
    computer.controller.cancel()
    assert computer.phase == Phase.IDLE


def test_a_text_that_cannot_be_pasted_is_kept_in_the_history():
    computer = Computer()

    def busy(text):
        raise VoxaError("Another app is using the clipboard.")

    computer.write_text = busy
    computer.press()
    computer.press()
    computer.join()
    assert (computer.pasted, computer.entries) == ([], ["Hello there."])
    assert (computer.phase, "history" in computer.controller.state.message) == (Phase.FAILED, True)


def test_a_snippet_is_pasted_as_saved_in_prompt_mode():
    computer = Computer(prompt_mode=True)
    for saved, pasted in (([], "Rewritten."), ([Snippet("hello there", "me@example.com")], "me@example.com")):
        computer.saved = saved
        computer.press()
        computer.press()
        computer.join()
        assert computer.pasted[-1] == pasted


def test_a_microphone_that_goes_away_still_gives_the_words_so_far():
    computer = Computer()
    computer.press()
    computer.controller.recorder.on_lost()
    computer.join()
    assert computer.pasted == ["Hello there."]
    assert (computer.phase, "microphone" in computer.controller.state.message) == (Phase.FAILED, True)
    computer.controller.recorder.on_lost()  # nothing is recording now
    assert computer.pasted == ["Hello there."]


def test_a_problem_with_showing_the_state_does_not_leave_the_microphone_on():
    computer, stops = Computer(), []
    computer.press()
    computer.during["stop"] = lambda: stops.append(True)

    def broken(state):
        raise VoxaError("The data file is busy.")

    computer.controller._on_state = broken
    computer.press()
    computer.join()
    assert (stops, computer.pasted, computer.phase) == ([True], ["Hello there."], Phase.IDLE)


def test_a_busy_data_file_does_not_lose_the_words():
    computer = Computer()
    computer.press()

    def busy():
        raise VoxaError("The data file is busy.")

    computer.settings = computer.words = computer.snippets = busy
    computer.press()
    computer.join()
    assert computer.pasted == ["Hello there."]


def test_lending_the_microphone_finishes_a_recording_and_never_stops_one():
    computer, stops = Computer(), []
    computer.press()
    computer.during["stop"] = lambda: stops.append(True)
    computer.controller.take_back_microphone()
    assert stops == []
    computer.controller.lend_microphone(lambda level: None)
    computer.join()
    assert computer.pasted == ["Hello there."]
