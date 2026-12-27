"""Run recordings through the whole app and time them, from the shortcut to the paste.

    python -m benchmarks.whole_app recordings/s02.wav recordings/l03.wav
    python -m benchmarks.whole_app --prompt recordings/s02.wav       with prompt mode and the local writing model

Real: the models, the controller, the clean-up, the data file (in a temporary folder) and the windows, which are drawn
off screen. Stand-ins: the keyboard, the microphone, the clipboard and the app that gets the text. So it never touches
what the user is doing. It prints times and word counts, not the words. Needs the GPU and both models.
"""
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np
from PySide6.QtWidgets import QApplication

from voxa.app import VoxaApp, WatchedStore, real_parts
from voxa.types import Phase, Target

RATE, BLOCK = 16_000, 480


class Microphone:
    feed = None

    def microphones(self) -> list[str]:
        return []

    def start(self, on_audio, on_level) -> None:
        self.feed = on_audio

    def stop(self) -> None:
        self.feed = None


class Clipboard:
    text = "what the user copied"

    def snapshot(self) -> str:
        return self.text

    def restore(self, snapshot: str) -> None:
        self.text = snapshot

    def write_text(self, text: str) -> None:
        self.text = text

    def read_text(self) -> str:
        return self.text


class Desktop:
    def __init__(self, clipboard: Clipboard):
        self._clipboard, self.pasted = clipboard, []

    def warm_up(self) -> None: ...

    def foreground(self) -> Target:
        return Target(1, "notepad.exe", "notepad", False)

    def activate(self, target: Target) -> bool:
        return True

    def press_paste(self) -> None:
        self.pasted.append((time.perf_counter(), self._clipboard.text))

    def press_enter(self) -> None: ...

    def selection(self, target: Target) -> None:
        return None


class Hook:
    active = False

    def __init__(self, matcher, on_action, on_escape):
        self.matcher, self.on_action = matcher, on_action

    def start(self) -> None: ...

    def stop(self) -> None: ...


def read(path: str) -> np.ndarray:
    with wave.open(path) as file:
        if file.getframerate() != RATE:
            raise SystemExit(f"{path} is not a {RATE} Hz recording")
        return np.frombuffer(file.readframes(file.getnframes()), np.int16).astype(np.float32) / 32768


def main() -> int:
    prompt, clips = "--prompt" in sys.argv, [name for name in sys.argv[1:] if name != "--prompt"]
    if not clips:
        raise SystemExit(__doc__)
    qt = QApplication([])
    qt.setQuitOnLastWindowClosed(False)
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        store = WatchedStore(Path(folder) / "voxa.db")
        store.update_settings(setup_done=True, prompt_mode=prompt, writing_model="local" if prompt else "claude")
        parts, microphone, clipboard = real_parts(store), Microphone(), Clipboard()
        desktop = Desktop(clipboard)
        parts.recorder, parts.clipboard, parts.desktop, parts.hook = microphone, clipboard, desktop, Hook
        app = VoxaApp(parts)

        def wait_until(done) -> None:
            while not done():
                qt.processEvents()
                time.sleep(0.002)

        started = time.perf_counter()
        app.start(hidden=True)
        wait_until(app._speech_ready.is_set)
        if prompt:
            parts.server.model()
        print(f"ready in {time.perf_counter() - started:.1f} s")
        for clip in clips:
            audio = read(clip)
            app.hook.on_action("dictate")
            for start in range(0, len(audio), BLOCK):
                microphone.feed(audio[start:start + BLOCK])
                time.sleep(BLOCK / RATE)  # as fast as someone talks
                qt.processEvents()
            before, stopped = len(desktop.pasted), time.perf_counter()
            app.hook.on_action("dictate")
            wait_until(lambda: app.controller.state.phase != Phase.WORKING)
            if len(desktop.pasted) == before:
                failed = True
                print(f"{Path(clip).name}: nothing was pasted. {app.controller.state.message}")
                continue
            at, text = desktop.pasted[-1]
            print(f"{Path(clip).name}: {len(audio) / RATE:.1f} s of speech, pasted after {at - stopped:.2f} s, "
                  f"{len(text.split())} words")
        print("the user's clipboard came back:", clipboard.text == Clipboard.text)
        app.stop()
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
