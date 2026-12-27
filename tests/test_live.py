"""What the acceptance tests do not cover: threads, long recordings, and which samples reach the model.

In the audio here every sample holds its own position, so the tests can see exactly what was sent.
"""
import threading
import time

import numpy as np
import pytest

from voxa.live import CONTEXT, MARGIN, MAX_PART_S, LiveTranscriber

RATE = 16_000
SCALE = 2**24  # float32 holds whole numbers up to this exactly


def numbered(seconds):
    return (np.arange(seconds * RATE) / SCALE).astype(np.float32)


def positions(audio):
    return np.rint(audio * SCALE).astype(int)


class KnownSpeech:
    """A detector that is told where the speech is, in samples from the start of the recording."""

    def __init__(self, *ranges):
        self.ranges = ranges
        self.heard = 0

    def speech(self, audio):
        self.heard += len(audio)
        first = positions(audio[:1])[0]
        inside = [(max(start - first, 0), min(end - first, len(audio))) for start, end in self.ranges]
        return [(start, end) for start, end in inside if start < end]


class Listener:
    """A transcriber that remembers what it was sent, and can be held up."""

    def __init__(self, hold=None):
        self.sent = []
        self.hold = hold
        self.started = threading.Event()
        self.running = self.most_running = 0

    def transcribe(self, audio):
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        self.started.set()
        if self.hold:
            self.hold.wait(timeout=5)
        self.sent.append(positions(audio))
        self.running -= 1
        return f"part{len(self.sent)}"


def run_now(job):
    job()


def feed(live, audio, block=1600):
    for start in range(0, len(audio), block):
        live.feed(audio[start:start + block])


def seconds(*ranges):
    return [(int(start * RATE), int(end * RATE)) for start, end in ranges]


def test_soft_sounds_around_speech_are_sent_but_nothing_twice():
    speech = seconds((1, 8), (8.15, 15), (17, 24), (24.2, 31), (33, 40))
    listener = Listener()
    live = LiveTranscriber(listener, KnownSpeech(*speech), run=run_now)
    live.start()
    feed(live, numbered(42))
    live.finish()
    assert len(listener.sent) > 1
    sent = np.concatenate(listener.sent)
    assert (np.diff(sent) > 0).all()  # in order, no sample twice
    assert sent[0] == speech[0][0] - MARGIN
    assert sent[-1] == speech[-1][1] + MARGIN - 1
    for start, end in speech:
        assert np.isin(np.arange(start, end), sent).all()


def test_a_long_recording_stays_quick_and_complete():
    minutes = 5
    speech = seconds(*((start, start + 5.5) for start in range(1, minutes * 60 - 6, 6)))
    listener, detector = Listener(), KnownSpeech(*speech)
    live = LiveTranscriber(listener, detector, run=run_now)
    live.start()
    audio = numbered(minutes * 60)
    feed(live, audio)
    live.finish()
    sent = np.concatenate(listener.sent)
    assert len(np.unique(sent)) == len(sent)
    assert sum(np.isin(np.arange(start, end), sent).all() for start, end in speech) == len(speech)
    assert detector.heard <= len(audio) * (1 + CONTEXT / RATE) + RATE  # not the whole recording again each time


def test_endless_speech_is_cut_at_a_quiet_moment():
    audio = np.ones(40 * RATE, dtype=np.float32)
    quiet = 27 * RATE
    audio[quiet - 2400:quiet + 2400] = 0.01

    class AllSpeech:
        def speech(self, audio):
            return [(0, len(audio))]

    lengths = []

    class Lengths:
        def transcribe(self, audio):
            lengths.append(len(audio))
            return "x"

    live = LiveTranscriber(Lengths(), AllSpeech(), run=run_now)
    live.start()
    feed(live, audio)
    live.finish()
    assert abs(lengths[0] - quiet) <= 2400
    assert sum(lengths) == len(audio)
    assert max(lengths) <= MAX_PART_S * RATE


def test_feed_does_not_wait_for_the_model():
    release = threading.Event()
    listener = Listener(hold=release)
    live = LiveTranscriber(listener, KnownSpeech(*seconds((0, 13), (14, 30))))
    live.start()
    audio = numbered(30)
    live.feed(audio[:20 * RATE])  # in one go, so the first job already has a finished part
    assert listener.started.wait(timeout=5)
    started = time.perf_counter()
    feed(live, audio[20 * RATE:])  # 100 blocks while the model is busy
    assert time.perf_counter() - started < 1
    release.set()
    live.finish()
    assert np.isin(np.arange(14 * RATE, 30 * RATE), np.concatenate(listener.sent)).all()


def test_the_microphone_may_reuse_its_buffer():
    listener = Listener()
    live = LiveTranscriber(listener, KnownSpeech((0, RATE)), run=run_now)
    live.start()
    buffer = numbered(1)[:, None]  # sounddevice gives one column per channel
    live.feed(buffer)
    buffer[:] = 0
    live.finish()
    assert listener.sent[0].tolist() == list(range(RATE))


def test_cancel_does_not_wait_and_frees_a_finish_that_is_waiting():
    release = threading.Event()
    listener = Listener(hold=release)
    live = LiveTranscriber(listener, KnownSpeech((0, 2 * RATE)))
    live.start()
    live.feed(numbered(2))
    texts = []
    waiting = threading.Thread(target=lambda: texts.append(live.finish()))
    waiting.start()
    assert listener.started.wait(timeout=5)
    live.cancel()
    waiting.join(timeout=2)
    assert texts == [""]  # while the model is still busy

    live.start()  # the next recording waits for its turn
    live.feed(numbered(2))
    release.set()
    assert live.finish() == "part2"
    assert listener.most_running == 1


def test_audio_outside_a_recording_is_ignored():
    listener = Listener()
    live = LiveTranscriber(listener, KnownSpeech((0, RATE)), run=run_now)
    live.feed(numbered(1))
    assert live.finish() == ""
    live.start()
    live.cancel()
    live.feed(numbered(1))
    assert live.finish() == ""
    assert listener.sent == []


def test_a_job_that_cannot_start_is_reported_by_finish():
    def broken_run(job):
        raise RuntimeError("no thread")

    live = LiveTranscriber(Listener(), KnownSpeech((0, RATE)), run=broken_run)
    live.start()
    feed(live, numbered(3))
    with pytest.raises(RuntimeError, match="no thread"):
        live.finish()
