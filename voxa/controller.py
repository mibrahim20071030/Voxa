"""Joins the parts: a shortcut starts a recording, the next one turns it into text and pastes it.

Threads: `handle` and `cancel` come from the shortcut thread or the window, audio from the microphone's thread, and
the work after a recording from `run`. `_lock` guards which job is current. It is never held while a model works, and
the audio callback never takes it, because stopping the microphone waits for that callback.
"""
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from voxa.paste import PasteResult, paste
from voxa.text import ProjectFiles, clean, find_snippet
from voxa.types import Mode, Phase, Settings, State, Target, VoxaError

log = logging.getLogger(__name__)

GENERAL_PROBLEM = "Something went wrong. Please try again."
NOT_PASTED = "Voxa could not paste your text, but it is saved in the history."
MICROPHONE_LOST = "The microphone stopped working. Check that it is connected, then try again."
PARTLY_HEARD = "The microphone stopped working, so only the words before that were {result}."


class _Cancelled(Exception):
    """The user cancelled this job, so it must stop without a trace."""


@dataclass(eq=False)
class _Job:
    """One recording and the work that follows it."""

    action: str
    mode: Mode
    target: Target
    selected: str = ""
    started: float = 0.0
    seconds: float = 0.0
    transcribing: bool = False
    microphone_lost: bool = False
    transcribed: threading.Event = field(default_factory=threading.Event)


class _Guarded:
    """A desktop or clipboard that refuses the named steps once the job is cancelled."""

    def __init__(self, inner, check: Callable[[], None], steps: set[str]):
        self._inner, self._check, self._steps = inner, check, steps

    def __getattr__(self, name: str):
        if name in self._steps:
            self._check()
        return getattr(self._inner, name)


class Controller:
    def __init__(self, *, recorder, live, desktop, clipboard, store, writer, on_state: Callable[[State], None],
                 on_level: Callable[[float], None] = lambda level: None, run: Callable[[Callable[[], None]], None],
                 clock: Callable[[], float] = time.monotonic, wait: Callable[[float], None] = time.sleep):
        self.recorder, self.live, self.desktop, self.clipboard = recorder, live, desktop, clipboard
        self.store, self.writer = store, writer
        self.state = State(Phase.IDLE)
        self._on_state, self._on_level = on_state, on_level
        self._run, self._clock, self._wait = run, clock, wait
        self._lock = threading.RLock()
        self._paste_lock = threading.RLock()  # a cancelled paste puts the clipboard back before the next one starts
        self._job: _Job | None = None         # the current job; a job that is not here has been cancelled
        self._cancelled: _Job | None = None   # cancelled while its speech was being transcribed
        self._files = ProjectFiles()
        self._known = {"settings": Settings(), "words": [], "snippets": []}  # as last read
        recorder.on_lost = self._microphone_lost

    # From the shortcuts and the window

    def handle(self, action: str) -> None:
        with self._lock:
            if self.state.phase == Phase.WORKING:
                return
            if self.state.phase != Phase.RECORDING:
                self._start(action)
                return
            job = self._stop()
        if job:  # outside the lock, because `run` may do the work at once
            self._hand_over(job)

    def cancel(self) -> None:
        with self._lock:
            job, self._job = self._job, None
            if job:
                self._cancelled = job if job.transcribing else None
                self._drop_recording()
            if self.state.phase != Phase.IDLE:
                self._show(State(Phase.IDLE))

    # The microphone, when setup shows how loud it is

    def lend_microphone(self, on_level: Callable[[float], None]) -> None:
        """A recording under way is finished first, so its words are not lost."""
        if self.state.phase == Phase.RECORDING:
            self.handle("dictate")
        with self._lock:
            if self.state.phase != Phase.RECORDING:
                self.recorder.start(lambda audio: None, on_level)

    def take_back_microphone(self) -> None:
        with self._lock:
            if self.state.phase != Phase.RECORDING:
                self.recorder.stop()

    # Recording

    def _start(self, action: str) -> None:
        mode = Mode.WRITE if action == "write" else Mode.DICTATE
        try:
            self._let_cancelled_job_go()
            job = self._new_job(action)
            mode, self._job = job.mode, job  # current before the microphone starts, because audio arrives at once
            self.live.start()
            job.started = self._clock()
            self.recorder.start(self._feed_for(job), self._level_for(job))
        except Exception as error:  # noqa: BLE001
            self._job = None
            self._drop_recording()
            self._show(self._failed(mode, error))
        else:
            self._show(State(Phase.RECORDING, mode))
            self._files.refresh(self._read("settings").project_folder)  # so the names are there when they are needed

    def _new_job(self, action: str) -> _Job:
        target = self.desktop.foreground()
        if action != "write":
            return _Job(action, Mode.PROMPT if self._read("settings").prompt_mode else Mode.DICTATE, target)
        selected = self.desktop.selection(target) or ""
        return _Job(action, Mode.EDIT if selected.strip() else Mode.WRITE, target, selected)

    def _let_cancelled_job_go(self) -> None:
        """Give a job cancelled just before it called `live.finish` time to make that call.

        Otherwise the call could land on the new recording. The call itself may take long, so the wait is short.
        """
        if self._cancelled:
            self._cancelled.transcribed.wait(0.05)
            self._cancelled = None

    def _feed_for(self, job: _Job) -> Callable[[np.ndarray], None]:
        def feed(audio: np.ndarray) -> None:
            if self._job is job:
                self.live.feed(audio)
        return feed

    def _level_for(self, job: _Job) -> Callable[[float], None]:
        def level(value: float) -> None:
            if self._job is job and self.state.phase == Phase.RECORDING:
                self._on_level(value)
        return level

    def _stop(self) -> _Job | None:
        job = self._job
        job.seconds = self._clock() - job.started
        self._show(State(Phase.WORKING, job.mode))
        try:
            self.recorder.stop()  # the last audio still reaches `live` before this returns
        except Exception as error:  # noqa: BLE001
            self._job = None
            self._drop_recording()
            self._show(self._failed(job.mode, error))
            return None
        return job if self._job is job else None

    def _microphone_lost(self) -> None:
        """No more sound arrives, so turn what was heard into text. Comes from a thread of the recorder."""
        with self._lock:
            if self.state.phase != Phase.RECORDING:
                return
            self._job.microphone_lost = True
            job = self._stop()
        if job:
            self._hand_over(job)

    def _drop_recording(self) -> None:
        for step in (self.recorder.stop, self.live.cancel):
            try:
                step()
            except Exception as error:  # noqa: BLE001
                log.error("Dropping a recording failed: %s", type(error).__name__)

    # The work after a recording

    def _hand_over(self, job: _Job) -> None:
        try:
            self._run(lambda: self._work(job))
        except Exception as error:  # noqa: BLE001
            self._end(job, self._failed(job.mode, error))

    def _work(self, job: _Job) -> None:
        try:
            self._end(job, self._turn_into_text(job))
        except _Cancelled:
            pass
        except Exception as error:  # noqa: BLE001
            self._end(job, self._failed(job.mode, error))

    def _turn_into_text(self, job: _Job) -> State:
        transcript = self._transcribe(job)
        nothing = State(Phase.FAILED, job.mode, MICROPHONE_LOST) if job.microphone_lost else State(Phase.IDLE)
        if not transcript.strip():
            return nothing
        settings, snippets = self._read("settings"), self._read("snippets")
        files = self._files.names(settings.project_folder)
        words = clean(transcript, exact=settings.exact_words, words=self._read("words"), snippets=snippets, files=files)
        if not words.strip():
            return nothing
        self._check(job)
        as_saved = job.mode == Mode.PROMPT and find_snippet(transcript, snippets) is not None
        text = words if as_saved else self._compose(job, words, files)
        try:
            result = self._paste(job, text, settings)
        except _Cancelled:
            raise
        except Exception as error:
            log.error("Pasting failed: %s", type(error).__name__)
            self._save(job, text, "not pasted")
            raise VoxaError(NOT_PASTED) from error
        self._save(job, text, result)
        if job.microphone_lost:
            return State(Phase.FAILED, job.mode, PARTLY_HEARD.format(result=result))
        return State(Phase.IDLE) if result == PasteResult.PASTED else State(Phase.COPIED, job.mode)

    def _read(self, name: str):
        """Settings, words or snippets. As last known when the data file is busy, because the user's words come first."""
        try:
            self._known[name] = getattr(self.store, name)()
        except VoxaError as error:
            log.warning("Reading the %s failed: %s", name, type(error).__name__)
        return self._known[name]

    def _transcribe(self, job: _Job) -> str:
        with self._lock:
            self._check(job)
            job.transcribing = True
        try:
            transcript = self.live.finish()
        finally:
            job.transcribing = False
            job.transcribed.set()
        self._check(job)
        return transcript

    def _compose(self, job: _Job, words: str, files: list[str]) -> str:
        if job.mode == Mode.WRITE:
            return self.writer.write(words)
        if job.mode == Mode.EDIT:
            return self.writer.edit(job.selected, words)
        if job.mode == Mode.PROMPT:
            try:
                return self.writer.prompt(words, files)
            except VoxaError:
                return words  # the plain words are still useful
        return words

    def _paste(self, job: _Job, text: str, settings: Settings) -> PasteResult:
        def check() -> None:
            self._check(job)

        desktop = _Guarded(self.desktop, check, {"activate", "press_paste", "press_enter"})
        clipboard = _Guarded(self.clipboard, check, {"write_text"})
        with self._paste_lock:
            return paste(text, job.target, desktop, clipboard, press_enter=settings.press_enter, wait=self._wait)

    def _save(self, job: _Job, text: str, result: str) -> None:
        used = "used_write" if job.action == "write" else "used_dictate"
        with self._lock:  # so a cancel comes either before saving or after it
            self._check(job)
            try:
                self.store.add_entry(job.mode, job.target.app, text, job.seconds)
                if not getattr(self.store.settings(), used):
                    self.store.update_settings(**{used: True})
            except Exception as error:
                log.error("Saving to the history failed: %s", type(error).__name__)
                raise VoxaError(f"Your text was {result}, but it could not be saved in the history.") from error

    def _check(self, job: _Job) -> None:
        if self._job is not job:
            raise _Cancelled

    def _end(self, job: _Job, state: State) -> None:
        with self._lock:
            if self._job is job:
                self._job = None
                self._show(state)

    # State

    def _show(self, state: State) -> None:
        self.state = state
        try:
            self._on_state(state)
        except Exception as error:  # noqa: BLE001 - a problem with showing it must not leave the microphone on
            log.error("Showing the state failed: %s", type(error).__name__)

    def _failed(self, mode: Mode, error: Exception) -> State:
        if isinstance(error, VoxaError):
            return State(Phase.FAILED, mode, str(error))
        log.error("%s failed: %s", mode, type(error).__name__)  # the name only: the text may hold the user's words
        return State(Phase.FAILED, mode, GENERAL_PROBLEM)
