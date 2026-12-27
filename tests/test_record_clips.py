"""The recording tool must keep the script and the clips in step. No microphone is used here."""
import importlib.util
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("record_clips", ROOT / "tools" / "record_clips.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_script_has_short_and_one_minute_clips():
    clips = tool.read_script()
    assert 20 <= sum(clip_id.startswith("s") for clip_id in clips) <= 30
    long_clips = [text for clip_id, text in clips.items() if clip_id.startswith("l")]
    assert len(long_clips) == 3
    assert all(130 <= len(text.split()) <= 180 for text in long_clips)


@pytest.mark.parametrize("bad", ["s01 no separator", "s01 |", "| text", "s01 | one\ns01 | two"])
def test_bad_script_lines_are_refused(tmp_path, bad):
    path = tmp_path / "script.txt"
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(ValueError):
        tool.read_script(path)


def test_finished_clips_are_skipped_unless_redone(tmp_path):
    clips = {"s01": "one", "s02": "two"}
    tool.save(tmp_path / "s01.wav", b"\x01\x00" * 100)
    assert tool.clips_to_record(clips, tmp_path, []) == ["s02"]
    assert tool.clips_to_record(clips, tmp_path, ["s01"]) == ["s01"]
    with pytest.raises(ValueError):
        tool.clips_to_record(clips, tmp_path, ["s99"])


def test_saved_clip_is_16_khz_mono(tmp_path):
    tool.save(tmp_path / "s01.wav", b"\x01\x00" * 100)
    with wave.open(str(tmp_path / "s01.wav")) as file:
        assert (file.getframerate(), file.getnchannels(), file.getsampwidth(), file.getnframes()) == (16_000, 1, 2, 100)
    assert [path.name for path in tmp_path.iterdir()] == ["s01.wav"]


def test_unusable_clips_are_flagged():
    assert tool.problem_with(peak=10_000, seconds=3) == ""
    assert "short" in tool.problem_with(peak=10_000, seconds=0.1)
    assert "quiet" in tool.problem_with(peak=100, seconds=3)
    assert "loud" in tool.problem_with(peak=32_767, seconds=3)
