"""Record the voice clips used to compare speech models.

    .venv\\Scripts\\python.exe tools\\record_clips.py            record every clip that is missing
    .venv\\Scripts\\python.exe tools\\record_clips.py --redo s04 record one clip again
    .venv\\Scripts\\python.exe tools\\record_clips.py --list     show the microphones
    .venv\\Scripts\\python.exe tools\\record_clips.py --mic 2    use another microphone

Clips are saved as 16 kHz mono WAV files in recordings/, which git ignores: this repo is public and
your voice is private. Nothing is sent anywhere. You can stop at any time and carry on later.
"""
import argparse
import sys
import textwrap
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "benchmarks" / "recording_script.txt"
OUT_DIR = ROOT / "recordings"
RATE = 16_000  # the sample rate speech models expect
FULL_SCALE = 32_767  # the loudest value a 16-bit sample can hold


def read_script(path: Path = SCRIPT) -> dict[str, str]:
    """The clips to record, as {id: text}, in the order of the file."""
    clips: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        clip_id, separator, text = (part.strip() for part in line.partition("|"))
        if not separator or not clip_id or not text or clip_id in clips:
            raise ValueError(f"Bad or repeated line in {path.name}: {line!r}")
        clips[clip_id] = text
    return clips


def clips_to_record(clips: dict[str, str], out_dir: Path, redo: list[str]) -> list[str]:
    """The clips asked for with --redo, or else every clip that has no file yet."""
    unknown = [clip_id for clip_id in redo if clip_id not in clips]
    if unknown:
        raise ValueError(f"No clip called {', '.join(unknown)}")
    return redo or [clip_id for clip_id in clips if not (out_dir / f"{clip_id}.wav").exists()]


def problem_with(peak: int, seconds: float) -> str:
    """Why a clip should be recorded again, or an empty string if it sounds usable."""
    if seconds < 0.4:
        return "That was too short."
    if peak < FULL_SCALE * 0.03:
        return "That was very quiet. Check the microphone or move closer."
    if peak >= FULL_SCALE:
        return "That was too loud and got cut off. Move back a little."
    return ""


def card(number: int, total: int, text: str) -> str:
    """The sentence to read, set apart so it cannot be missed."""
    line = "=" * 70
    sentence = textwrap.fill(text, width=66, initial_indent="  ", subsequent_indent="  ")
    return f"\n\n{line}\n  CLIP {number} OF {total}. READ THIS OUT LOUD:\n\n{sentence}\n{line}\n"


def save(path: Path, samples: bytes) -> None:
    """Write next to the final file and then rename, so a crash never leaves half a clip."""
    path.parent.mkdir(exist_ok=True)
    partial = path.with_suffix(".part")
    with wave.open(str(partial), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(samples)
    partial.replace(path)


def record(sd, np, mic: int | None):
    """Record until Enter is pressed."""
    chunks = []
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", device=mic,
                        callback=lambda data, *_: chunks.append(data.copy())):
        input("  RECORDING NOW. Read the sentence above, then press Enter to stop. ")
    return np.concatenate(chunks) if chunks else np.zeros((0, 1), dtype="int16")


def record_clip(sd, np, mic: int | None, path: Path) -> None:
    """Record one clip, again and again until the human keeps it."""
    while True:
        input("  Press Enter, then start reading. ")
        audio = record(sd, np, mic)
        peak = int(np.abs(audio.astype("int32")).max()) if len(audio) else 0
        problem = problem_with(peak, len(audio) / RATE)
        print(f"  {problem or 'Sounds good.'} ({len(audio) / RATE:.1f} seconds)")
        while True:
            answer = input("  Enter = keep, r = record again, p = play it back: ").strip().lower()
            if answer == "p" and len(audio):
                sd.play(audio, RATE)
                sd.wait()
            elif answer == "r":
                break
            elif answer == "":
                save(path, audio.tobytes())
                return


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Record the voice clips used to compare speech models.")
    parser.add_argument("--redo", nargs="+", default=[], metavar="ID", help="record these clips again")
    parser.add_argument("--mic", type=int, help="microphone number from --list")
    parser.add_argument("--list", action="store_true", help="show the microphones")
    args = parser.parse_args()

    # Imported here so the tests can load this file where there is no audio system, such as CI.
    import numpy as np
    import sounddevice as sd

    if args.list:
        for index, device in enumerate(sd.query_devices()):
            if device["max_input_channels"] and device["hostapi"] == sd.default.hostapi:
                print(f"{index}: {device['name']}")
        return 0

    clips = read_script()
    try:
        todo = clips_to_record(clips, OUT_DIR, args.redo)
        microphone = sd.query_devices(args.mic, "input")["name"]
        sd.check_input_settings(device=args.mic, samplerate=RATE, channels=1, dtype="int16")
    except (ValueError, sd.PortAudioError) as error:
        print(error)
        return 1
    print(f"Microphone: {microphone}\nClips to record: {len(todo)} of {len(clips)}")
    print("Read exactly what is written, in your normal voice. Ctrl+C stops; finished clips are kept.")
    try:
        for number, clip_id in enumerate(todo, 1):
            print(card(number, len(todo), clips[clip_id]))
            record_clip(sd, np, args.mic, OUT_DIR / f"{clip_id}.wav")
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run the same command to carry on.")
        return 0
    print(f"\nAll done. The clips are in {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
