"""The secret scan must stop model API keys and voice recordings from reaching this public repo.

The fake keys are joined from pieces so that this file does not trip the scan itself.
"""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("checks", ROOT / "tools" / "checks.py")
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)

NAME = "GEMINI_API" + "_KEY"


def scan(tmp_path, monkeypatch, name, text):
    monkeypatch.setattr(checks, "ROOT", tmp_path)
    (tmp_path / name).write_text(text, encoding="utf-8")
    return checks.check_secrets([name])


@pytest.mark.parametrize("text", [
    "key = 'sk-" + "ant-api03-" + "a1B2" * 10 + "'",
    "key = 'AI" + "za" + "a1B2c" * 7 + "'",
    "key = 'sk-" + "0a1b" * 8 + "'",
    NAME + "=anything",
    NAME + ' = "anything"',
    '{"' + NAME + '": "anything"}',
    'os.environ["' + NAME + '"] = "anything"',
])
def test_model_keys_are_blocked(tmp_path, monkeypatch, text):
    assert scan(tmp_path, monkeypatch, "env.example", text)


@pytest.mark.parametrize("text", [
    NAME + "=\nDEEPSEEK_API" + "_KEY=\n",
    NAME + "=<your key>",
    NAME + ' = os.environ.get("' + NAME + '")',
    'key = os.environ["' + NAME + '"]',
    "task-" + "0a1b" * 8,
])
def test_names_without_values_are_allowed(tmp_path, monkeypatch, text):
    assert scan(tmp_path, monkeypatch, "env.example", text) == []


@pytest.mark.parametrize("name", ["me.wav", "ME.WAV", "a.flac", "a.mp3", "a.m4a"])
def test_audio_files_are_blocked(tmp_path, monkeypatch, name):
    assert scan(tmp_path, monkeypatch, name, "")
