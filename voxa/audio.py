"""The microphone: 16 kHz mono sound, handed on in small blocks. Nothing is kept or written to disk."""
import contextlib
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from voxa.types import VoxaError

log = logging.getLogger(__name__)

RATE = 16_000
BLOCK_S = 0.03
LOST_S, LOOK_EVERY_S = 2.5, 0.5     # a microphone that is silent still sends blocks, so none at all means it is gone
QUIET_DB, LOUD_DB = -55.0, -15.0  # what the pill shows as no sound and as full height
NO_SOUND_SYSTEM = "Voxa could not reach the Windows sound system. Restart the laptop and try again."

OnAudio = Callable[[np.ndarray], None]
OnLevel = Callable[[float], None]


class LevelMeter:
    """How loud the voice is, from 0 to 1. It rises quickly and falls slowly, so the wave looks calm."""

    def __init__(self):
        self._level = 0.0

    def update(self, audio: np.ndarray) -> float:
        loudness = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        decibels = 20 * np.log10(max(loudness, 1e-6))
        level = float(np.clip((decibels - QUIET_DB) / (LOUD_DB - QUIET_DB), 0, 1))
        self._level += (level - self._level) * (0.6 if level > self._level else 0.2)
        return self._level


class Resampler:
    """Turns sound of another rate into 16 kHz, block by block, without clicks between the blocks."""

    def __init__(self, rate: int):
        self._step = rate / RATE
        if rate > RATE:  # remove what 16 kHz cannot hold, or it comes back as noise
            taps, cutoff = 2 * round(24 * self._step) + 1, 0.45 / self._step
            positions = np.arange(taps) - taps // 2
            kernel = np.sinc(2 * cutoff * positions) * np.hanning(taps)
            self._kernel = kernel / kernel.sum()
        else:
            self._kernel = np.ones(1)
        self._tail = np.zeros(len(self._kernel) - 1)
        self._last = np.zeros(1)  # the last filtered sample, to join the blocks
        self._next = 1.0          # where the next output sample falls, counted from `_last`

    def feed(self, audio: np.ndarray) -> np.ndarray:
        if not len(audio):
            return np.zeros(0, dtype=np.float32)
        joined = np.concatenate([self._tail, audio])
        self._tail = joined[len(joined) - len(self._tail):]
        filtered = np.concatenate([self._last, np.convolve(joined, self._kernel, "valid")])
        positions = np.arange(self._next, len(filtered) - 1 + 1e-9, self._step)
        self._next += len(positions) * self._step - (len(filtered) - 1)
        self._last = filtered[-1:]
        return np.interp(positions, np.arange(len(filtered)), filtered).astype(np.float32)


class MicrophoneRecorder:
    """`microphone` returns the name chosen in Settings, or "" for the Windows default. It is asked at every start.

    Everything that touches the sound system runs on one thread, because Windows ties the microphone to the thread
    that opened it, while recordings start and stop from different ones.

    `on_lost` is called, on a thread of its own, when a recording gets no more sound.
    """

    def __init__(self, microphone: Callable[[], str] = lambda: ""):
        self._microphone = microphone
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voxa-microphone")
        self._stream = None
        self.on_lost: Callable[[], None] = lambda: None

    def start(self, on_audio: OnAudio, on_level: OnLevel) -> None:
        self._thread.submit(self._start, on_audio, on_level).result()

    def stop(self) -> None:
        """Returns after the last sound has been handed on. Safe to call when nothing is recording."""
        self._thread.submit(self._stop).result()

    def microphones(self) -> list[str]:
        """The names to choose from in Settings."""
        return self._thread.submit(self._names).result()

    # On the microphone's thread

    def _start(self, on_audio: OnAudio, on_level: OnLevel) -> None:
        self._stop()
        sd = _sound_system()
        name = self._microphone()
        last = [0.0]  # when the last sound came

        def heard(audio: np.ndarray) -> None:
            last[0] = time.monotonic()
            on_audio(audio)

        for _ in range(2):  # Windows sometimes refuses once, for example while a headset connects
            _look_again(sd)
            for device, settings in _ways_to_open(sd, name):
                try:
                    self._stream = _open(sd, device, settings, heard, on_level)
                    last[0] = time.monotonic()
                    threading.Thread(target=self._watch, args=(self._stream, last), name="voxa-listening", daemon=True).start()
                    return
                except (sd.PortAudioError, ValueError) as error:
                    log.info("The microphone did not open this way: %s", error)
        raise VoxaError(self._problem(sd, name))

    def _watch(self, stream, last: list[float]) -> None:
        while self._stream is stream:
            time.sleep(LOOK_EVERY_S)
            if self._stream is stream and time.monotonic() - last[0] > LOST_S:
                log.warning("The microphone sends no more sound")
                self.on_lost()
                return

    def _problem(self, sd, name: str) -> str:
        if not any(device["max_input_channels"] for device in sd.query_devices()):
            return "No microphone was found. Plug one in and try again."
        if name and name not in _inputs(sd):
            return f"The microphone {name} is not connected. Plug it in or choose another one in Settings."
        return "Voxa could not use the microphone. Check that Windows lets apps use it, then try again."

    def _stop(self) -> None:
        stream, self._stream = self._stream, None
        if not stream:
            return
        for step in (stream.stop, stream.close):
            try:
                step()
            except Exception as error:  # noqa: BLE001 - unplugged while recording: what was heard so far is still useful
                log.warning("The microphone did not stop cleanly: %s", type(error).__name__)

    def _names(self) -> list[str]:
        sd = _sound_system()
        if not self._stream:
            _look_again(sd)
        try:
            return list(_inputs(sd))
        except sd.PortAudioError as error:
            raise VoxaError(NO_SOUND_SYSTEM) from error


def _sound_system():
    try:
        import sounddevice
    except Exception as error:  # it starts the sound system while it is imported, and has an error type of its own
        raise VoxaError(NO_SOUND_SYSTEM) from error
    return sounddevice


def _look_again(sd) -> None:
    """Read the devices and the Windows default again, or a microphone plugged in since would be missed (40 ms).

    The library offers this only through these two functions.
    """
    with contextlib.suppress(sd.PortAudioError):
        sd._terminate()
    try:
        sd._initialize()
    except sd.PortAudioError as error:
        raise VoxaError(NO_SOUND_SYSTEM) from error


def _inputs(sd) -> dict[str, int]:
    """Microphones by name. Only through WASAPI, because Windows lists each one several times, some with cut-off names."""
    systems = [index for index, system in enumerate(sd.query_hostapis()) if "WASAPI" in system["name"]]
    return {device["name"]: index for index, device in enumerate(sd.query_devices())
            if device["max_input_channels"] and device["hostapi"] in systems}


def _ways_to_open(sd, name: str) -> list[tuple[int | None, dict]]:
    """The device and settings to try, best first: 16 kHz from Windows, and else what the device itself offers."""
    device, extra = None, {}  # None = the Windows default
    if name:
        device = _inputs(sd).get(name)
        if device is None:
            return []
        extra = {"extra_settings": sd.WasapiSettings(auto_convert=True)}
    try:
        info = sd.query_devices(device, "input")
    except (sd.PortAudioError, ValueError):
        return []
    rate = round(info["default_samplerate"])
    return [(device, {"samplerate": RATE, "channels": 1, **extra}),
            (device, {"samplerate": rate, "channels": 1}),
            (device, {"samplerate": rate, "channels": info["max_input_channels"]})]


def _open(sd, device: int | None, settings: dict, on_audio: OnAudio, on_level: OnLevel):
    meter = LevelMeter()
    resampler = None if settings["samplerate"] == RATE else Resampler(settings["samplerate"])

    def on_block(data: np.ndarray, frames: int, when, status) -> None:
        audio = data.mean(axis=1, dtype=np.float32)  # also a copy: the library uses `data` again
        if resampler:
            audio = resampler.feed(audio)
        on_audio(audio)
        on_level(meter.update(audio))

    stream = sd.InputStream(device=device, dtype="float32", blocksize=round(settings["samplerate"] * BLOCK_S),
                            callback=on_block, **settings)
    try:
        stream.start()
    except Exception:
        stream.close()
        raise
    return stream
