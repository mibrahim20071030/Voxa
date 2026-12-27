"""Turns a recording into text while the user is still talking.

Audio arrives on the microphone's thread, which must never wait. So `feed` only puts it aside, and one
background job at a time looks for speech in the new audio and transcribes each part that is finished.
"""
import itertools
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np

RATE = 16_000
MAX_PART_S = 30  # the speech model splits longer audio by itself, without caring about words

SCAN_EVERY = RATE  # look for speech after each second of new audio
CONTEXT = RATE  # heard again at each look, because the detector needs a moment to settle in
END_PAUSE = RATE // 2  # this much silence after the last speech counts as a pause
JOIN = RATE // 10  # a shorter gap is part of a word, not a pause
MARGIN = RATE // 5  # sent along on each side of the speech, so soft first and last sounds are not lost
LONGEST_SPEECH = MAX_PART_S * RATE - 2 * MARGIN
QUIET_SEARCH = 5 * RATE  # when there is no pause at all, cut at the quietest moment of the last 5 seconds
QUIET_WINDOW = RATE // 10

Range = tuple[int, int]


def split_at_pauses(ranges: list[Range], max_samples: int) -> list[Range]:
    """Join neighbouring speech into parts of at most `max_samples`. Only longer speech is cut inside."""
    parts: list[Range] = []
    for start, end in _cut_long(ranges, max_samples):
        if parts and end - parts[-1][0] <= max_samples:
            parts[-1] = (parts[-1][0], end)
        else:
            parts.append((start, end))
    return parts


def _cut_long(ranges: list[Range], max_samples: int) -> Iterator[Range]:
    for start, end in ranges:
        for piece in range(start, end, max_samples):
            yield piece, min(piece + max_samples, end)


class _Recording:
    """One recording. Positions are samples from its start.

    `blocks`, `new`, `ended` and `cancelled` are shared between threads. Only the running job uses the rest.
    """

    def __init__(self) -> None:
        self.blocks: list[np.ndarray] = []  # fed, but not looked at yet
        self.new = 0  # samples in `blocks`
        self.ended = False
        self.cancelled = False
        self.error: Exception | None = None
        self.texts: list[str] = []
        self.audio = np.zeros(0, dtype=np.float32)  # what is still needed
        self.first = 0  # position of audio[0]; everything before it is finished with
        self.scanned = 0  # the detector has heard everything before this
        self.ranges: list[Range] = []  # speech that is not transcribed yet

    def cut(self, start: int, end: int) -> np.ndarray:
        return self.audio[start - self.first:end - self.first]

    def forget_before(self, position: int) -> None:
        self.audio = self.audio[position - self.first:]
        self.first = position
        self.ranges = [(max(start, position), end) for start, end in self.ranges if end > position]


class LiveTranscriber:
    def __init__(self, transcriber, detector, *, part_s: float = 12,
                 run: Callable[[Callable[[], None]], object] | None = None) -> None:
        self._transcriber = transcriber
        self._detector = detector
        self._part = int(part_s * RATE)
        # One thread that stays: starting one per job would cost time, and PyTorch sets itself up again in each.
        self._run = run or ThreadPoolExecutor(max_workers=1, thread_name_prefix="voxa-speech").submit
        self._changed = threading.Condition()  # guards what threads share; never held during a model call
        self._busy = False  # a job is waiting or running
        self._recording: _Recording | None = None
        self._finishing: _Recording | None = None  # its text is still being made

    def start(self) -> None:
        self.cancel()
        with self._changed:
            self._recording = _Recording()

    def feed(self, audio: np.ndarray) -> None:
        """Runs inside the microphone's callback: returns at once and never raises."""
        recording = self._recording
        if recording is None:
            return
        try:
            block = np.array(audio, dtype=np.float32).reshape(-1)  # a copy: the microphone reuses its buffer
            with self._changed:
                if recording.ended or recording.cancelled:
                    return
                recording.blocks.append(block)
                recording.new += len(block)
                if self._busy or recording.error or recording.new < SCAN_EVERY:
                    return
                self._busy = True
            self._submit(recording)
        except Exception as error:  # noqa: BLE001 - finish() raises it instead
            recording.error = error

    def finish(self) -> str:
        """Transcribe what is left and return all the text. Raises the model's error if it had one."""
        with self._changed:
            recording, self._recording = self._recording, None
            if recording is None:
                return ""
            recording.ended = True
            self._finishing = recording  # so cancel() can still stop it
            self._changed.wait_for(lambda: not self._busy or recording.cancelled)
            work = not (recording.cancelled or recording.error)
            self._busy = self._busy or work
        if work:
            self._submit(recording)
            with self._changed:
                self._changed.wait_for(lambda: not self._busy or recording.cancelled)
                if self._finishing is recording:
                    self._finishing = None  # done, so its audio can be freed
        if recording.cancelled:
            return ""
        if recording.error:
            raise recording.error
        return " ".join(text for text in recording.texts if text)

    def cancel(self) -> None:
        """Returns at once. A part the model is busy with is thrown away when it is done."""
        with self._changed:
            for recording in (self._recording, self._finishing):
                if recording:
                    recording.cancelled = True
            self._recording = self._finishing = None
            self._changed.notify_all()

    def _submit(self, recording: _Recording) -> None:
        try:
            self._run(lambda: self._job(recording))
        except Exception as error:  # noqa: BLE001 - finish() raises it instead
            self._done(recording, error)

    def _job(self, recording: _Recording) -> None:
        error = None
        try:
            self._work(recording)
        except Exception as problem:  # noqa: BLE001 - finish() raises it instead
            error = problem
        self._done(recording, error)

    def _done(self, recording: _Recording, error: Exception | None) -> None:
        with self._changed:
            recording.error = recording.error or error
            self._busy = False
            self._changed.notify_all()

    def _work(self, recording: _Recording) -> None:
        with self._changed:
            blocks, recording.blocks, recording.new = recording.blocks, [], 0
            last = recording.ended
        recording.audio = np.concatenate([recording.audio, *blocks])
        self._scan(recording)
        while not recording.cancelled and (part := self._next_part(recording, last)):
            recording.texts.append(self._transcriber.transcribe(recording.cut(*part)).strip())
            recording.forget_before(part[1])
        if not recording.ranges:  # only silence: keep just enough for the next look
            recording.forget_before(max(recording.first, recording.scanned - CONTEXT))

    def _scan(self, recording: _Recording) -> None:
        """Find speech in the new audio. The last moments are heard again: they were cut off in the last look."""
        begin = max(recording.first, recording.scanned - CONTEXT)
        seam = max(recording.first, recording.scanned - CONTEXT // 2)  # from here the new look counts
        end = recording.first + len(recording.audio)
        if end == recording.scanned:
            return
        found = [(begin + start, begin + stop) for start, stop in self._detector.speech(recording.cut(begin, end))]
        before = [(start, min(stop, seam)) for start, stop in recording.ranges if start < seam]
        after = [(max(start, seam), stop) for start, stop in found if stop > seam]
        recording.ranges = _joined(before + after)
        recording.scanned = end

    def _next_part(self, recording: _Recording, last: bool) -> Range | None:
        """The next part to transcribe, or None to wait for more audio."""
        ranges = recording.ranges
        if not ranges:
            return None
        start, end = ranges[0][0], ranges[-1][1]
        if last or end - start > LONGEST_SPEECH:
            ranges = _cut_first_at_quiet(recording)
            _, stop = split_at_pauses(ranges, LONGEST_SPEECH)[0]
        elif recording.scanned - start >= self._part:
            stop = self._best_pause(recording)
        else:
            return None
        if stop is None:
            return None
        following = next((later for later, _ in ranges if later >= stop), None)
        limit = recording.scanned if following is None else (stop + following) // 2
        return max(recording.first, start - MARGIN), min(limit, stop + MARGIN)

    def _best_pause(self, recording: _Recording) -> int | None:
        """Where the speech before the longest pause ends. Very short parts are worse for the model, so avoid them."""
        ranges = recording.ranges
        pauses = [(later[0] - earlier[1], earlier[1]) for earlier, later in itertools.pairwise(ranges)]
        silence = recording.scanned - ranges[-1][1]
        if silence >= END_PAUSE:
            pauses.append((silence, ranges[-1][1]))
        long_enough = [pause for pause in pauses if pause[1] - ranges[0][0] >= self._part // 2]
        return max(long_enough or pauses, default=(0, None))[1]


def _joined(ranges: list[Range]) -> list[Range]:
    joined: list[Range] = []
    for start, end in ranges:
        if joined and start - joined[-1][1] < JOIN:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    return joined


def _cut_first_at_quiet(recording: _Recording) -> list[Range]:
    """The ranges, with the first one cut at a quiet moment if it does not fit in one part."""
    (start, end), *rest = recording.ranges
    if end - start <= LONGEST_SPEECH:
        return recording.ranges
    search = start + LONGEST_SPEECH - QUIET_SEARCH
    windows = recording.cut(search, start + LONGEST_SPEECH).reshape(-1, QUIET_WINDOW)
    quietest = int(np.argmin((windows**2).mean(axis=1)))
    cut = search + quietest * QUIET_WINDOW + QUIET_WINDOW // 2
    return [(start, cut), (cut, end), *rest]
