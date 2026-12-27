"""Layer 2: long dictations are transcribed in parts while the user talks, with no word lost, and fast enough."""
import importlib.util
import itertools
import os
import random
import shutil
import socket
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from voxa.live import MAX_PART_S, LiveTranscriber, split_at_pauses
from voxa.speech import CohereTranscriber, SileroDetector
from voxa.types import ModelError, VoxaError

RATE = 16_000
ROOT = Path(__file__).resolve().parents[2]


# --- Joining speech into parts, and cutting only at pauses ---

def samples_in(ranges):
    return [sample for start, end in ranges for sample in range(start, end)]


@pytest.mark.parametrize(("ranges", "limit", "parts"), [
    ([], 30, []),
    ([(5, 20)], 30, [(5, 20)]),
    ([(0, 30)], 30, [(0, 30)]),                        # one range of exactly the limit
    ([(0, 10), (20, 30)], 30, [(0, 30)]),              # the pause between them counts towards the length
    ([(0, 10), (20, 30)], 29, [(0, 10), (20, 30)]),    # one sample too long together, so break at the pause
])
def test_short_ranges_are_joined_up_to_the_limit(ranges, limit, parts):
    assert split_at_pauses(ranges, limit) == parts


def test_parts_keep_all_speech_in_order_and_break_only_at_pauses():
    chance = random.Random(1)  # the same 200 made-up recordings every time
    for _ in range(200):
        ranges, position = [], 0
        for _ in range(chance.randint(1, 12)):
            start = position + chance.randint(1, 15)
            position = start + chance.randint(1, 30)
            ranges.append((start, position))

        parts = split_at_pauses(ranges, 30)

        assert all(0 < end - start <= 30 for start, end in parts)
        assert all(before[1] <= after[0] for before, after in itertools.pairwise(parts))  # in order, no overlap
        assert set(samples_in(ranges)) <= set(samples_in(parts))
        assert {start for start, _ in parts} <= {start for start, _ in ranges}
        assert {end for _, end in parts} <= {end for _, end in ranges}


@pytest.mark.parametrize("ranges", [
    [(0, 31)],
    [(10, 110)],
    [(0, 10), (20, 95), (100, 110)],  # a long range between two short ones
])
def test_speech_without_a_pause_is_cut_into_pieces_that_fit(ranges):
    parts = split_at_pauses(ranges, 30)
    assert all(0 < end - start <= 30 for start, end in parts)
    covered = samples_in(parts)
    assert covered == sorted(set(covered))  # in order, nothing repeated
    assert set(samples_in(ranges)) <= set(covered)


# --- Transcribing while the user talks, with a fake model ---
# In the fake audio, word 7 is half a second of the value 0.007 and silence is 0. The fake model "hears" the
# values, so a lost, repeated or swapped word shows up in the text.

def say(*phrases):
    """Audio of phrases (lists of word numbers), with a one-second pause after each."""
    pieces = [np.zeros(0)]
    for phrase in phrases:
        pieces += [np.full(RATE // 2, word / 1000) for word in phrase] + [np.zeros(RATE)]
    return np.concatenate(pieces).astype(np.float32)


def text_of(*phrases):
    return " ".join(f"w{word}" for phrase in phrases for word in phrase)


# One minute: 12 phrases of 4 seconds, each followed by a 1-second pause.
MINUTE = [range(first, first + 8) for first in range(1, 97, 8)]


class FakeDetector:
    def speech(self, audio):
        loud = np.concatenate(([0], (audio != 0).astype(int), [0]))
        edges = np.flatnonzero(np.diff(loud)).tolist()
        return list(zip(edges[::2], edges[1::2]))


class FakeTranscriber:
    def __init__(self, fail_on_call=0, replies=None):
        self.lengths = []    # samples in each piece sent to the model
        self.heard = 0       # samples of speech sent in total
        self.fail_on_call = fail_on_call
        self.replies = replies

    def load(self):
        pass

    def transcribe(self, audio):
        self.lengths.append(len(audio))
        self.heard += int(np.count_nonzero(audio))
        if len(self.lengths) == self.fail_on_call:
            raise ModelError("The speech model stopped working.")
        if self.replies:
            return self.replies.pop(0)
        values = np.rint(audio * 1000).astype(int)
        starts = np.flatnonzero(np.diff(values, prepend=0))
        return " ".join(f"w{value}" for value in values[starts] if value)


def run_now(job):
    """`run` is given a job to do, as in the Controller. The tests do it at once instead of in the background."""
    job()


def feed(live, audio, sizes=(1600,)):
    """Send audio in blocks, going round the sizes, like a microphone does."""
    position = turn = 0
    while position < len(audio):
        size = sizes[turn % len(sizes)]
        live.feed(audio[position:position + size])
        position, turn = position + size, turn + 1


def test_parts_are_transcribed_while_the_user_is_still_talking():
    transcriber = FakeTranscriber()
    live = LiveTranscriber(transcriber, FakeDetector(), part_s=12, run=run_now)
    live.start()
    audio = say(*MINUTE)
    feed(live, audio)
    assert transcriber.heard > np.count_nonzero(audio) / 2  # most of the work is done before the user stops
    assert live.finish() == text_of(*MINUTE)


@pytest.mark.parametrize("options", [{"run": run_now}, {}], ids=["run at once", "the app's own background run"])
@pytest.mark.parametrize("sizes", [(160,), (4097,), (1, 0, 7999, 333), (60 * RATE,)],
                         ids=["tiny blocks", "odd blocks", "mixed and empty blocks", "all at once"])
def test_no_word_is_lost_repeated_or_moved(sizes, options):
    transcriber = FakeTranscriber()
    live = LiveTranscriber(transcriber, FakeDetector(), **options)
    live.start()
    audio = say(*MINUTE)
    feed(live, audio, sizes)
    assert live.finish() == text_of(*MINUTE)
    assert transcriber.heard == np.count_nonzero(audio)  # not even the start or end of a word is missing


def test_the_last_word_is_kept_when_the_user_stops_without_a_pause():
    live = LiveTranscriber(FakeTranscriber(), FakeDetector(), run=run_now)
    live.start()
    feed(live, say([1, 2], [3])[:-RATE])
    assert live.finish() == "w1 w2 w3"


@pytest.mark.parametrize("phrases", [MINUTE, [range(1, 121)]], ids=["with pauses", "without any pause"])
def test_a_minute_of_talking_never_sends_a_piece_that_is_too_long(phrases):
    transcriber = FakeTranscriber()
    live = LiveTranscriber(transcriber, FakeDetector(), run=run_now)
    live.start()
    audio = say(*phrases)
    feed(live, audio)
    live.finish()
    assert max(transcriber.lengths) <= MAX_PART_S * RATE
    assert transcriber.heard == np.count_nonzero(audio)  # all the speech was sent, once


def test_a_long_sentence_is_not_cut_in_the_middle():
    sentence = range(1, 41)  # 20 seconds without a pause: longer than part_s, but it fits in one piece
    transcriber = FakeTranscriber()
    live = LiveTranscriber(transcriber, FakeDetector(), part_s=12, run=run_now)
    live.start()
    feed(live, say(sentence))
    assert live.finish() == text_of(sentence)
    assert len(transcriber.lengths) == 1


def test_parts_are_joined_with_single_spaces():
    # The model may add spaces of its own, or find no words in a part.
    transcriber = FakeTranscriber(replies=[" one", "", "two "] + [""] * 20)
    live = LiveTranscriber(transcriber, FakeDetector(), run=run_now)
    live.start()
    feed(live, say(*MINUTE))
    assert live.finish() == "one two"


@pytest.mark.parametrize("seconds", [0, 3, 60])
def test_silence_gives_no_text_and_never_reaches_the_model(seconds):
    transcriber = FakeTranscriber()
    live = LiveTranscriber(transcriber, FakeDetector(), run=run_now)
    live.start()
    feed(live, np.zeros(seconds * RATE, dtype=np.float32))
    assert live.finish() == ""
    assert transcriber.lengths == []


@pytest.mark.parametrize("end", ["finish", "cancel"])
@pytest.mark.parametrize("earlier", [[range(200, 204)], [range(200 + n, 208 + n) for n in range(0, 96, 8)]],
                         ids=["short", "one minute"])
def test_nothing_from_the_last_recording_appears_in_the_next(earlier, end):
    live = LiveTranscriber(FakeTranscriber(), FakeDetector(), run=run_now)
    live.start()
    feed(live, say(*earlier))
    getattr(live, end)()
    live.start()
    feed(live, say([1, 2, 3]))
    assert live.finish() == "w1 w2 w3"


def test_a_part_still_being_transcribed_at_cancel_does_not_appear_later():
    release = threading.Event()

    class SlowTranscriber(FakeTranscriber):
        def transcribe(self, audio):
            release.wait(timeout=2)
            return super().transcribe(audio)

    live = LiveTranscriber(SlowTranscriber(), FakeDetector())
    live.start()
    live.feed(say(*(range(200 + n, 208 + n) for n in range(0, 32, 8))))  # 20 seconds, so a part is under way
    live.cancel()
    live.start()
    feed(live, say([1, 2, 3]))
    release.set()
    assert live.finish() == "w1 w2 w3"


@pytest.mark.parametrize("options", [{"run": run_now}, {}], ids=["run at once", "the app's own background run"])
@pytest.mark.parametrize("phrases", [MINUTE, [[1, 2]]], ids=["while talking", "after stopping"])
def test_a_model_failure_reaches_whoever_asked_for_the_text(phrases, options):
    live = LiveTranscriber(FakeTranscriber(fail_on_call=1), FakeDetector(), **options)
    live.start()
    feed(live, say(*phrases))  # must not raise here: this runs inside the microphone's callback
    with pytest.raises(ModelError, match="stopped working"):
        live.finish()


# --- The real model on the human's recordings. Skipped where the recordings, GPU or model files are missing. ---

LEFT_OUT = {"s01"}  # the recording does not hold its sentence

# Share of words wrong, ums ignored. Measured for Cohere Transcribe 2.0 Nano (progress.md, "Speech model results"):
# 4.2% on short clips and 0.9% on long ones. The simpler word matching below scores the same saved results at
# 5.9% (14 of 237 words) and 0.9% (4 of 459), because it counts "back end" for "backend" as a mistake.
# The limits leave room for 4 more wrong words in the short clips and 5 more in the long ones.
MOST_WRONG = {"short": 0.08, "long": 0.02}

# The target is 1 second from stop to paste. Cleaning the text may take 0.05 s of it (contract, layer 4).
SLOWEST_S = 0.95

NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
DIGITS = {word: str(number) for number, word in enumerate(NUMBERS)}


def words(text, filler):
    """Lower-case words. "checks.py" and "checks dot py", "I'm" and "I am", and "four" and "4" count as the same."""
    text = filler.sub(" ", text).lower().replace("’", "'").replace("'m", " am").replace("'re", " are")
    text = "".join(letter if letter.isalnum() or letter == "'" else " " for letter in text)
    return [DIGITS.get(word, word) for word in text.split() if word not in ("dot", "underscore")]


@pytest.fixture(scope="module")
def real_results():
    """For every clip: its kind, wrong words, words in the script, and seconds from stop to text."""
    spec = importlib.util.spec_from_file_location("compare_speech", ROOT / "benchmarks" / "compare_speech.py")
    benchmark = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(benchmark)
    script = {clip: text for clip, text in benchmark.read_script().items() if clip not in LEFT_OUT}
    if not all((benchmark.OUT_DIR / f"{clip}.wav").exists() for clip in script):
        pytest.skip("the voice recordings are not on this computer (tools/record_clips.py makes them)")
    if not shutil.which("nvidia-smi"):
        pytest.skip("this computer has no NVIDIA GPU")

    real_connect = socket.socket.connect

    def only_this_computer(self, address):
        if address[0] not in ("127.0.0.1", "::1"):
            raise FileNotFoundError("this test never downloads anything")
        return real_connect(self, address)

    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(os.environ, "HF_HUB_OFFLINE", "1")
        patch.setattr(socket.socket, "connect", only_this_computer)
        transcriber, detector = CohereTranscriber(), SileroDetector()
        try:
            transcriber.load()
            detector.speech(np.zeros(RATE, dtype=np.float32))
        except (VoxaError, FileNotFoundError) as error:
            pytest.skip(f"the speech model files are not ready on this computer: {error}")

        results = {}
        for clip, text in script.items():
            # Parts are transcribed inside feed(), so finish() has only what is left when the user stops.
            live = LiveTranscriber(transcriber, detector, run=run_now)
            live.start()
            feed(live, benchmark.load_clip(clip))
            stopped = time.perf_counter()
            heard = live.finish()
            seconds = time.perf_counter() - stopped
            expected = words(text, benchmark.FILLER)
            wrong = benchmark.word_errors(expected, words(heard, benchmark.FILLER))
            results[clip] = ("short" if clip.startswith("s") else "long", wrong, len(expected), seconds)
        return results


@pytest.mark.parametrize("kind", ["short", "long"])
def test_real_recordings_are_heard_accurately(real_results, kind):
    wrong = {clip: errors for clip, (its_kind, errors, _, _) in real_results.items() if its_kind == kind}
    total = sum(count for its_kind, _, count, _ in real_results.values() if its_kind == kind)
    assert sum(wrong.values()) / total <= MOST_WRONG[kind], f"wrong words per clip: {wrong}"


@pytest.mark.parametrize("kind", ["short", "long"])
def test_real_recordings_become_text_within_the_target_time(real_results, kind):
    seconds = {clip: round(taken, 2) for clip, (its_kind, _, _, taken) in real_results.items() if its_kind == kind}
    assert max(seconds.values()) <= SLOWEST_S, f"seconds per clip: {seconds}"
